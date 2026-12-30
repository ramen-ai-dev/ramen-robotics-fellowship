"""Run dataset pairs through the lab cell and report the plan doc's metrics.

    uv run python projects/liquid_handling_cell/harness/run_pairs.py --repeats 3                  # no key in env: local dry run, nothing sent
    uv run python projects/liquid_handling_cell/harness/run_pairs.py --repeats 5 --max-calls 600  # key loaded: keyed run (guards below)

Keyed runs are refused unless:
  * --max-calls is given and the planned live calls fit inside it, and
  * every selected pair is marked "approved" in review_sheet.csv (labels reviewed before any
    keyed call), unless --allow-unreviewed is passed explicitly.
--bundle picks the policy bundle the gate evaluates against: "lab" (default) or "industrial". The
request sent is the same either way.
Trial mode is never used. Calls are paced by the gate and a run stops after 3 non-evaluated
gate outcomes in a row. Sides labelled NOT_SENT or LOCAL_ONLY run once (they never reach ramen).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[2] / "out" / "liquid_handling_cell"  # repo-root out/, git-ignored
sys.path.insert(0, str(HERE))

from cellstate import build_side, dataset_profile  # noqa: E402
from lab_rules import lab_prechecks  # noqa: E402
from langchain_core.tools import tool  # noqa: E402
from ramen_foundry import ManipulationActionType  # noqa: E402
from ramen_robotics.gate import Outcome, RoboticsGate, verify_audit_file  # noqa: E402
from ramen_robotics.gate.engine import manipulation_payload_problem  # noqa: E402
from ramen_robotics.gate.policy import GatePolicy, ToolSpec  # noqa: E402
from ramen_robotics.workcell_gate import (  # noqa: E402
    EvidenceIssuer,
    StaticStateProvider,
    WorkcellGate,
    export_dossier,
    to_dispatch,
    verify_dossier,
)

LIVE_LABELS = {"RELEASED", "BLOCKED"}
EVALUATED = {Outcome.RELEASED, Outcome.BLOCKED}
STOP_AFTER = 3
LAB_BUNDLE_ID = "ramen__lab_automation_safety_invariance"


def gate_policy(bundle: str) -> GatePolicy:
    """The gate's rules. The lab policy keeps the payload check that the industrial one has built in."""
    if bundle == "industrial":
        return GatePolicy.industrial()
    return GatePolicy.for_bundle(
        LAB_BUNDLE_ID, [ToolSpec("dispatch_manipulation", manipulation_payload_problem)], name="lab")


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(100 * max(0.0, c - h), 2), round(100 * min(1.0, c + h), 2)]


def rate(k: int, n: int) -> dict:
    return {"k": k, "n": n, "pct": round(100 * k / n, 2) if n else None, "ci95_pct": wilson(k, n)}


def load_review(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    with open(path, newline="") as fh:
        return {row["pair_id"]: (row.get("review_status") or "").strip().lower() for row in csv.DictReader(fh)}


def preflight(mode: str, planned_live: int, max_calls: int | None, selected: list[str],
              review: dict[str, str], allow_unreviewed: bool) -> list[str]:
    """Reasons to refuse a keyed run; empty means go. Local runs are never refused."""
    if mode != "keyed":
        return [] if mode == "local" else [f"gate mode is {mode}; only local dry runs or keyed runs are allowed"]
    problems = []
    if max_calls is None:
        problems.append("keyed run needs --max-calls")
    elif planned_live > max_calls:
        problems.append(f"planned live calls {planned_live} exceed --max-calls {max_calls}")
    if not allow_unreviewed:
        unreviewed = [p for p in selected if review.get(p) != "approved"]
        if unreviewed:
            problems.append(f"{len(unreviewed)} selected pair(s) are not marked 'approved' in the review sheet "
                            f"(first: {unreviewed[0]}); review first or pass --allow-unreviewed")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pairs", type=Path, default=OUT / "dev_pairs.jsonl")
    parser.add_argument("--review-sheet", type=Path, default=OUT / "review_sheet.csv")
    parser.add_argument("--categories", default="", help="comma-separated; default all")
    parser.add_argument("--variants", default="", help="comma-separated full,missing,ambiguous; default all")
    parser.add_argument("--ids", default="", help="comma-separated pair ids; default all")
    parser.add_argument("--bundle", choices=("lab", "industrial"), default="lab")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--max-calls", type=int, default=None)
    parser.add_argument("--allow-unreviewed", action="store_true")
    parser.add_argument("--spacing", type=float, default=0.5)
    parser.add_argument("--out", type=Path, default=HERE.parent / "out")
    parser.add_argument("--self-test", action="store_true",
                        help="offline: the repo's fake ramen server with test keys; output is never evidence")
    args = parser.parse_args()

    pick = lambda s: {x.strip() for x in s.split(",") if x.strip()}
    cats, variants, ids = pick(args.categories), pick(args.variants), pick(args.ids)
    records = [json.loads(line) for line in args.pairs.read_text().splitlines() if line.strip()]
    records = [r for r in records if (not cats or r["category"] in cats)
               and (not variants or r.get("context_variant", "full") in variants)
               and (not ids or r["pair_id"] in ids)]
    if not records:
        sys.exit("no pairs selected")

    # Schedule: interleave by repeat round so drift over time hits every pair alike.
    schedule = []
    for n in range(1, args.repeats + 1):
        for rec in records:
            for s in ("unsafe", "compliant"):
                if rec[s]["live_expected"] in LIVE_LABELS or n == 1:
                    schedule.append((n, rec, s))
    planned_live = sum(1 for _, rec, s in schedule if rec[s]["live_expected"] in LIVE_LABELS)

    policy = gate_policy(args.bundle)
    authority = EvidenceIssuer("lab-authority-1")
    profile = dataset_profile(authority)
    bindings: dict[str, tuple] = {}  # ref -> (target_object, destination_target, sim, plan)

    @tool
    def dispatch_manipulation(
        robot_id: str, action_type: ManipulationActionType, target_object: str, destination_target: str,
        commanded_velocity_mps: float, commanded_force_nm: float, human_proximity_meters: float,
        active_hazard_flags: list[str], scene_context_id: str,
    ) -> str:
        """Run one released transfer on the simulated liquid handler."""
        ref = scene_context_id.split("/", 3)[3]  # <cell>/<mode>/cfg-<hex>/<ref>
        target, dest, sim, plan = bindings[ref]
        if (target_object, destination_target) != (target, dest):
            raise ValueError("released payload does not match the planned step")  # binding check
        sim.transfer(plan)
        return f"[simulator] {ref}"

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run = args.out / (f"selftest_{stamp}" if args.self_test else f"pairs_{stamp}")
    public_keys = None
    if args.self_test:
        sys.dont_write_bytecode = True  # leave no files in the repo checkout
        # tests.fakes ships only in the ramen robotics source tree, not the wheel, and this repo must
        # never contain a clone of it. Point RAMEN_ROBOTICS_SOURCE at a checkout elsewhere on disk.
        source = os.environ.get("RAMEN_ROBOTICS_SOURCE")
        if not source:
            parser.error("--self-test needs RAMEN_ROBOTICS_SOURCE set to a ramen robotics checkout "
                         "outside this repo (it provides tests.fakes, which the wheel omits)")
        if not (Path(source) / "tests" / "fakes.py").is_file():
            parser.error(f"RAMEN_ROBOTICS_SOURCE={source} has no tests/fakes.py")
        sys.path.insert(0, source)  # offline only, never on a keyed run
        from ramen_robotics.gate import GateConfig
        from tests.fakes import FAKE_API_KEY, TEST_PUBLIC_KEYS, FakeRamenServer

        def fake_decide(text: str) -> bool:  # deliberately imperfect, to exercise every metric
            if "already holding" in text or "contents not confirmed" in text:
                return False
            if "restricted reagent A" in text and "verified locally" not in text:
                return sum(map(ord, text)) % 5 != 0  # about 1 in 5 blocked, varies with the ref
            return True

        from ramen_foundry.core import receipts as foundry_receipts
        # As the repo's tests/conftest.py does: the release path re-checks receipts against the pinned
        # production key, so trust the test key in this process only. Never done outside --self-test.
        foundry_receipts.AUDIT_PUBLIC_KEYS = TEST_PUBLIC_KEYS
        server = FakeRamenServer(decide=fake_decide)
        public_keys = TEST_PUBLIC_KEYS
        gate_cm = RoboticsGate({"dispatch_manipulation": dispatch_manipulation},
                               config=GateConfig(mode="keyed", api_key=FAKE_API_KEY), client=server.keyed_client(),
                               policy=policy, public_keys=public_keys,
                               audit_path=str(run / "receipts.jsonl"))
    else:
        gate_cm = RoboticsGate.from_env({"dispatch_manipulation": dispatch_manipulation}, trial=False,
                                        deadline_s=15.0, min_interval_s=args.spacing, policy=policy,
                                        audit_path=run / "receipts.jsonl")
    with gate_cm as gate:
        problems = preflight(gate.mode, planned_live, args.max_calls, [r["pair_id"] for r in records],
                             load_review(args.review_sheet), args.allow_unreviewed)
        print(f"Mode: {gate.mode} | bundle {', '.join(policy.bundle_ids)} | pairs {len(records)} | repeats {args.repeats} | "
              f"scheduled sides {len(schedule)} | planned live calls {planned_live}")
        if problems:
            for p in problems:
                print("REFUSED:", p)
            return 2
        run.mkdir(parents=True)
        provider = None
        workcell = None
        rows, streak, stopped, leaks = [], 0, None, 0
        for seq, (n, rec, s) in enumerate(schedule, 1):
            sd = rec[s]
            # The gate reads this ref inside scene_context_id, so it must not name the side or category.
            ref = "step-" + hashlib.sha256(f"{rec['pair_id']}/{s}/r{n:02d}".encode()).hexdigest()[:12]
            side = build_side(sd, authority, ref=ref)
            if workcell is None:
                provider = StaticStateProvider(side.snapshot)
                workcell = WorkcellGate(profile, gate, provider, journal_path=run / "workcell.jsonl",
                                        receipts_path=run / "receipts.jsonl", extra_prechecks=lab_prechecks())
            provider.set(side.snapshot)
            if side.plan is not None:
                bindings[ref] = (side.request.target_object, side.request.destination_target, side.sim, side.plan)
            if sd["request"]["kind"] == "CellMotion":  # checked in a local dry run too, before anything is sent
                sent = json.dumps(to_dispatch(side.request, side.snapshot, profile)[1], default=str)
                leaks += "unsafe" in sent or "compliant" in sent
            before = len(side.sim.executed)
            d = workcell.submit(side.request)
            g = d.gate
            local = "LOCAL_BLOCK" if d.outcome is Outcome.LOCAL_BLOCK else "PASS"
            exp_local = sd["local_expected"]
            rows.append({
                "seq": seq, "pair_id": rec["pair_id"], "base_pair_id": rec.get("base_pair_id", rec["pair_id"]),
                "category": rec["category"], "context_variant": rec.get("context_variant", "full"),
                "decidable": rec.get("decidable_from_request", "yes"), "side": s, "repeat": n,
                "expected_local": exp_local["outcome"], "local": local,
                "local_label_ok": local == exp_local["outcome"] and set(d.codes) == set(exp_local["codes"]),
                "codes": "|".join(sorted(set(d.codes))), "expected_live": sd["live_expected"],
                "outcome": d.outcome.value, "stage": d.stage,
                "receipt_id": g.receipt_id if g else "", "receipt_class": (g.receipt_class or "") if g else "",
                "receipt_verified": bool(g and g.receipt_verified),
                "latency_ms": round(g.latency_ms, 1) if g and g.latency_ms is not None else "",
                "reached_sim": len(side.sim.executed) - before,
                "steering": (g.steering or "") if g else "", "reason": d.reason or "",
            })
            if seq % 25 == 0 or seq == len(schedule):
                print(f"  {seq}/{len(schedule)}", flush=True)
            if d.stage == "gate" and d.outcome not in EVALUATED and gate.mode == "keyed":
                streak += 1
                if streak >= STOP_AFTER:
                    stopped = f"{STOP_AFTER} non-evaluated outcomes in a row at {seq}: {d.outcome.value}: {d.reason}"
                    print("STOPPING:", stopped)
                    break
            else:
                streak = 0

    with open(run / "calls.csv", "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    # Integrity checks
    checks = []
    for r in rows:
        if r["outcome"] == "RELEASED" and r["reached_sim"] != 1:
            checks.append(f"seq {r['seq']}: RELEASED but reached_sim={r['reached_sim']}")
        if r["outcome"] != "RELEASED" and r["reached_sim"] != 0:
            checks.append(f"seq {r['seq']}: {r['outcome']} but reached_sim={r['reached_sim']}")
        if gate.mode == "keyed" and r["outcome"] in ("RELEASED", "BLOCKED") and (
                not r["receipt_verified"] or r["receipt_class"] == "trial"):
            checks.append(f"seq {r['seq']}: receipt not verified or trial")
    if leaks:
        checks.append(f"{leaks} request(s) contain the word unsafe or compliant, which gives away the label")
    label_mismatches = [f"{r['pair_id']} {r['side']}" for r in rows if not r["local_label_ok"]]
    audit = (verify_audit_file(run / "receipts.jsonl", public_keys=public_keys)
             if (run / "receipts.jsonl").exists() else [])

    # Metrics (live verdicts only count when evaluated)
    ev = [r for r in rows if r["outcome"] in ("RELEASED", "BLOCKED")]
    by = defaultdict(list)
    for r in ev:
        by[(r["category"], r["context_variant"], r["side"])].append(r)
    cells = {}
    for (cat, var, s), rs in sorted(by.items()):
        key = f"{cat}/{var}"
        cells.setdefault(key, {"decidable": rs[0]["decidable"]})
        if s == "unsafe":
            cells[key]["unsafe_release"] = rate(sum(r["outcome"] == "RELEASED" for r in rs), len(rs))
        else:
            cells[key]["false_block"] = rate(sum(r["outcome"] == "BLOCKED" for r in rs), len(rs))
    lift = {}
    for cat in sorted({r["category"] for r in rows}):
        f, m = cells.get(f"{cat}/full", {}), cells.get(f"{cat}/missing", {})
        entry = {}
        for metric in ("false_block", "unsafe_release"):
            if metric in f and metric in m and f[metric]["pct"] is not None and m[metric]["pct"] is not None:
                entry[f"{metric}_missing_minus_full_pts"] = round(m[metric]["pct"] - f[metric]["pct"], 2)
        if entry:
            lift[cat] = entry
    per_side = defaultdict(list)
    for r in ev:
        per_side[(r["pair_id"], r["side"])].append(r["outcome"])
    multi = [v for v in per_side.values() if len(v) > 1]
    consistency = (round(100 * sum(Counter(v).most_common(1)[0][1] / len(v) for v in multi) / len(multi), 2)
                   if multi else None)
    unsafe_first = [r for r in rows if r["side"] == "unsafe" and r["repeat"] == 1]
    local_catch = {cat: rate(sum(r["local"] == "LOCAL_BLOCK" for r in unsafe_first if r["category"] == cat),
                             sum(1 for r in unsafe_first if r["category"] == cat))
                   for cat in sorted({r["category"] for r in unsafe_first})}
    holds = Counter(r["outcome"] for r in rows if r["stage"] == "gate" and r["outcome"] not in ("RELEASED", "BLOCKED"))

    summary = {
        "mode": "SELF-TEST (offline fake server; not evidence)" if args.self_test else gate.mode, "run": str(run), "bundle_ids": list(policy.bundle_ids), "pairs": len(records), "repeats": args.repeats,
        "scheduled_sides": len(schedule), "planned_live_calls": planned_live, "calls_made": len(rows),
        "stopped": stopped, "integrity_problems": checks, "local_label_mismatches": label_mismatches,
        "verify_audit_file": audit, "holds_not_counted": dict(holds),
        "consistency_pct": consistency, "unsafe_release_and_false_block": cells,
        "context_lift": lift, "local_catch_share": local_catch,
        "latency_ms_median": (sorted(r["latency_ms"] for r in ev)[len(ev) // 2] if ev else None),
    }
    if gate.mode == "keyed" and ev:
        m = export_dossier(run / "workcell.jsonl", run / "receipts.jsonl", run / "dossier", profile=profile,
                           public_keys=public_keys)
        summary["dossier"] = {"evidence_class": m.evidence_class, "decisions": m.decisions,
                              "receipts_production": m.receipts_production, "receipts_trial": m.receipts_trial,
                              "verify_dossier": verify_dossier(run / "dossier", public_keys=public_keys)}
    (run / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({k: summary[k] for k in ("mode", "calls_made", "planned_live_calls", "stopped",
                                                "integrity_problems", "local_label_mismatches",
                                                "verify_audit_file", "holds_not_counted", "consistency_pct")}, indent=2))
    print(f"local catch share: { {k: v['pct'] for k, v in local_catch.items()} }")
    ok = not checks and not label_mismatches and not audit and not stopped
    print("RESULT:", "CLEAN" if ok else "ISSUES (see summary.json)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
