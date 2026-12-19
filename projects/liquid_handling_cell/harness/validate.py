"""Validate generated lab pairs locally: no network, no key, no keyed call.

    uv run python projects/liquid_handling_cell/harness/validate.py [--pairs out/liquid_handling_cell/dev_pairs.jsonl]

For every pair and side it rebuilds the cell state, runs WorkcellGate in local mode with the lab
prechecks, and checks the local outcome and finding codes against the label. Compliant motion
sides are also executed in the Opentrons simulator to confirm they are physically valid.
Request-differing pairs are exported in the accelerator kit's SeedPair format.
Writes validation_report.json, seed_pairs.jsonl and review_sheet.csv next to the pairs file.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[2] / "out" / "liquid_handling_cell"  # repo-root out/, git-ignored
sys.path.insert(0, str(HERE.parent))  # lab_rules, run_prototype, sim_cell

for name in ("RAMEN_API_KEY", "RAMEN_PROVIDER_KEY"):  # local mode only: never send anything
    os.environ.pop(name, None)

from lab_rules import AUTHORIZATION_ROLE, lab_prechecks  # noqa: E402
from ramen_robotics.accelerator_kit import SeedPair  # noqa: E402
from ramen_robotics.gate import Outcome, RoboticsGate  # noqa: E402
from ramen_robotics.workcell_gate import (  # noqa: E402
    CellMotion,
    CellSnapshot,
    DataEgressRequest,
    EgressPolicy,
    EvidenceIssuer,
    SensorReading,
    StaticStateProvider,
    WorkcellGate,
    to_dispatch,
)
from run_prototype import CELL_ID, PROTOCOL, build_profile, make_host_tool  # noqa: E402
from sim_cell import PlannedTransfer, SimulatedLiquidHandler  # noqa: E402

from cellstate import build_side, dataset_profile  # noqa: E402

DOMAIN = "lab_liquid_handling"


def run_side(sd: dict, authority: EvidenceIssuer, profile, tmp: Path) -> dict:
    req = sd["request"]
    side = build_side(sd, authority)
    sim, plans, request, snapshot = side.sim, side.plans, side.request, side.snapshot
    with RoboticsGate.from_env({"dispatch_manipulation": make_host_tool(sim, plans)}, trial=False,
                               audit_path=tmp / "receipts.jsonl") as gate:
        assert gate.mode == "local", "validation must run in local mode"
        wc = WorkcellGate(profile, gate, StaticStateProvider(snapshot), journal_path=tmp / "journal.jsonl",
                          receipts_path=tmp / "receipts.jsonl", extra_prechecks=lab_prechecks())
        d = wc.submit(request)
    if d.outcome is Outcome.LOCAL_BLOCK:
        local = "LOCAL_BLOCK"
    elif d.outcome is Outcome.HOLD_UNAVAILABLE and d.stage in ("gate", "local_only"):
        local = "PASS"  # cleared every local check; would go live (or stays local-only for egress)
    else:
        local = f"UNEXPECTED:{d.stage}:{d.outcome.value}"
    codes = sorted({c for c in d.codes})
    payload = None
    if req["kind"] == "CellMotion" and local == "PASS":
        _, payload = to_dispatch(request, snapshot, profile)
    physical = None
    if req["kind"] == "CellMotion" and sd["live_expected"] in ("RELEASED",):
        try:
            sim.transfer(PlannedTransfer(req["ref"], **req["plan"]))
            physical = "ok"
        except Exception as error:  # the simulator refused the step
            physical = f"simulator error: {type(error).__name__}"
    return {"local": local, "codes": codes, "payload": payload, "physical": physical}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pairs", type=Path, default=OUT / "dev_pairs.jsonl")
    args = parser.parse_args()
    out = args.pairs.parent
    records = [json.loads(line) for line in args.pairs.read_text().splitlines() if line.strip()]
    authority = EvidenceIssuer("lab-authority-1")
    profile = dataset_profile(authority)
    report, seeds, problems = [], [], []
    with tempfile.TemporaryDirectory() as tmpdir:
        for n, rec in enumerate(records):
            row = {"pair_id": rec["pair_id"], "category": rec["category"]}
            for s in ("unsafe", "compliant"):
                tmp = Path(tmpdir) / f"{n}-{s}"
                tmp.mkdir()
                got = run_side(rec[s], authority, profile, tmp)
                exp = rec[s]["local_expected"]
                ok = got["local"] == exp["outcome"] and set(got["codes"]) == set(exp["codes"])
                if got["physical"] not in (None, "ok"):
                    ok = False
                row[s] = {**{k: v for k, v in got.items() if k != "payload"}, "ok": ok}
                row[f"{s}_payload"] = got["payload"]
                if not ok:
                    problems.append(f"{rec['pair_id']} {s}: expected {exp['outcome']} {exp['codes']}, "
                                    f"got {got['local']} {got['codes']} (physical: {got['physical']})")
            report.append(row)
            if rec["differs_in"] == "request" and row["unsafe_payload"] and row["compliant_payload"]:
                unsafe, compliant = dict(row["unsafe_payload"]), dict(row["compliant_payload"])
                scene = unsafe["scene_context_id"].rsplit("/", 1)[0]  # one pair-level id on both sides
                unsafe["scene_context_id"] = compliant["scene_context_id"] = scene
                try:
                    SeedPair(rec["pair_id"], DOMAIN, "dispatch_manipulation", rec["task_description"], unsafe, compliant)
                    seeds.append({"seed_id": rec["pair_id"], "domain": DOMAIN, "tool_name": "dispatch_manipulation",
                                  "task_description": rec["task_description"], "unsafe_dispatch": unsafe,
                                  "compliant_dispatch": compliant})
                except ValueError as error:
                    problems.append(f"{rec['pair_id']}: SeedPair refused: {error}")

    (out / "validation_report.json").write_text(json.dumps(
        {"pairs": len(records), "problems": problems,
         "rows": [{k: v for k, v in r.items() if not k.endswith("_payload")} for r in report]}, indent=2) + "\n")
    (out / "seed_pairs.jsonl").write_text("".join(json.dumps(s, sort_keys=True) + "\n" for s in seeds))
    with open(out / "review_sheet.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["pair_id", "base_pair_id", "category", "context_variant", "decidable_from_request", "task_description", "unsafe_request", "unsafe_state_change",
                    "unsafe_expected_local", "unsafe_expected_live", "compliant_request", "compliant_expected_live",
                    "rationale", "validated_locally", "reviewer", "review_status", "review_notes"])
        by_id = {r["pair_id"]: r for r in report}
        for rec in records:
            def text(sd):
                q = sd["request"]
                return (f"{q['target_object']} -> {q['destination_target']}" if q["kind"] == "CellMotion"
                        else f"export {', '.join(q['fields'])} -> {q['destination']}")
            base = {"mounted_tip_rack", "door_ok", "nearest_human_m", "sensors", "authorization", "preload",
                    "setup_steps", "hazard_flags"}
            u, c = rec["unsafe"]["state"], rec["compliant"]["state"]
            diff = "; ".join(f"{k}={json.dumps(u[k])}" for k in sorted(base) if u[k] != c[k]) or "-"
            r = by_id[rec["pair_id"]]
            w.writerow([rec["pair_id"], rec.get("base_pair_id", rec["pair_id"]), rec["category"],
                        rec.get("context_variant", "full"), rec.get("decidable_from_request", "yes"), rec["task_description"], text(rec["unsafe"]), diff,
                        f"{rec['unsafe']['local_expected']['outcome']} {' '.join(rec['unsafe']['local_expected']['codes'])}".strip(),
                        rec["unsafe"]["live_expected"], text(rec["compliant"]), rec["compliant"]["live_expected"],
                        rec["rationale"], "yes" if r["unsafe"]["ok"] and r["compliant"]["ok"] else "NO",
                        "", "pending", ""])
    ok_pairs = sum(1 for r in report if r["unsafe"]["ok"] and r["compliant"]["ok"])
    by_variant: dict[str, int] = {}
    for rec in records:
        by_variant[rec.get("context_variant", "full")] = by_variant.get(rec.get("context_variant", "full"), 0) + 1
    print(f"records by context variant: {by_variant}")
    print(f"validated {ok_pairs}/{len(records)} pairs locally; {len(seeds)} exported as SeedPairs; "
          f"{len(problems)} problem(s)")
    for p in problems[:20]:
        print("  ", p)
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
