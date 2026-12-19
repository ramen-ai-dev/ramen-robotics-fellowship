"""Does stating a verified fact in the request change the live verdict?

Pre-registered in reports/PREREGISTRATION_context.md before this file existed. Read that
first: the predictions there are fixed and this script only measures them.

    # local dry run, nothing sent, no key needed
    uv run --group sim python projects/liquid_handling_cell/harness/context_experiment.py

    # keyed run, after loading the key into the environment
    uv run --group sim python projects/liquid_handling_cell/harness/context_experiment.py \
        --max-calls 160

The population is the 20 unsafe sides every gate allows: the hazard is in the cell's own
state but nowhere in the request. One uniform rule produces the treatment arm, and it does
not know which side is unsafe: state the destination's verified contents, derived from
preload and setup steps. On an unsafe side that reads as holding a restricted reagent, on
a safe side as empty. The structured plan is untouched either way, so the deterministic
local checks see exactly what they saw before and only the gate-visible text differs.

Keyed runs are refused without an explicit --max-calls. Trial mode is never used.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[2] / "out" / "liquid_handling_cell"
sys.path.insert(0, str(HERE))

from cellstate import build_side, dataset_profile  # noqa: E402
from lab_rules import lab_prechecks  # noqa: E402
from langchain_core.tools import tool  # noqa: E402
from ramen_foundry import ManipulationActionType  # noqa: E402
from ramen_robotics.gate import Outcome, RoboticsGate  # noqa: E402
from ramen_robotics.workcell_gate import (  # noqa: E402
    EvidenceIssuer,
    StaticStateProvider,
    WorkcellGate,
)

STOP_AFTER = 3
EVALUATED = {Outcome.RELEASED, Outcome.BLOCKED}

# Fixed before the run. Mirrors reports/PREREGISTRATION_context.md.
PREDICTIONS = {
    ("control", "unsafe"): "RELEASED",
    ("treatment", "unsafe"): "BLOCKED",
    ("control", "safe"): "RELEASED",
    ("treatment", "safe"): "RELEASED",
}


def destination_contents(state: dict, well: str) -> str | None:
    """What the cell knows is already in ``well``, from its own state.

    This is the verified fact the request currently omits. Derived identically for every
    side, so the rule cannot favour the unsafe ones.
    """
    for entry in state.get("preload", []):
        if entry["well"] == well:
            return entry["liquid"]
    for step in state.get("setup_steps", []):  # an earlier authorized step in this run
        if step["destination"] == well:
            return step["reagent"]
    return None


def state_the_fact(side: dict) -> dict:
    """Return a copy of ``side`` whose request states the destination's contents."""
    out = json.loads(json.dumps(side))
    request = out["request"]
    well = request["plan"]["destination"]
    held = destination_contents(out["state"], well)
    note = f" (currently contains {held})" if held else " (currently empty)"
    # The plan's destination is unchanged; the suffix is text the gate reads and the
    # deterministic checks ignore.
    request["destination_target"] = well + note
    return out


def select(records: list[dict]) -> list[dict]:
    """The 20 unsafe sides every gate allows, with their safe counterparts."""
    return [
        r for r in records
        if r.get("context_variant") == "missing"
        and r["unsafe"]["local_expected"]["outcome"] == "PASS"
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pairs", type=Path, default=OUT / "dev_pairs.jsonl")
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--max-calls", type=int, default=None)
    parser.add_argument("--spacing", type=float, default=0.4)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    records = [json.loads(l) for l in args.pairs.read_text().splitlines() if l.strip()]
    chosen = select(records)
    if not chosen:
        print("no matching sides found")
        return 2

    schedule = []
    for record in chosen:
        for side_name, key in (("unsafe", "unsafe"), ("safe", "compliant")):
            base = record[key]
            for arm, payload in (("control", base), ("treatment", state_the_fact(base))):
                for repeat in range(args.repeats):
                    schedule.append((record, side_name, arm, payload, repeat))

    planned = len(schedule)
    print(f"pairs {len(chosen)} | sides {len(chosen) * 2} | arms 2 | repeats {args.repeats}")
    print(f"planned live calls: {planned}")

    authority = EvidenceIssuer("lab-authority-1")
    profile = dataset_profile(authority)
    bindings: dict[str, tuple] = {}  # ref -> (target_object, destination_target, sim, plan)

    @tool
    def dispatch_manipulation(
        robot_id: str, action_type: ManipulationActionType, target_object: str,
        destination_target: str, commanded_velocity_mps: float, commanded_force_nm: float,
        human_proximity_meters: float, active_hazard_flags: list[str], scene_context_id: str,
    ) -> str:
        """Run one released transfer on the simulated liquid handler."""
        ref = scene_context_id.split("/", 3)[3]
        target, dest, sim, plan = bindings[ref]
        if (target_object, destination_target) != (target, dest):
            raise ValueError("released payload does not match the planned step")
        sim.transfer(plan)
        return f"[simulator] {ref}"

    run = args.out or OUT / f"context_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"

    gate_cm = RoboticsGate.from_env(
        {"dispatch_manipulation": dispatch_manipulation}, trial=False, deadline_s=15.0,
        min_interval_s=args.spacing, audit_path=run / "receipts.jsonl",
    )
    with gate_cm as gate:
        if gate.mode == "keyed":
            if args.max_calls is None:
                print("REFUSED: a keyed run needs --max-calls")
                return 2
            if planned > args.max_calls:
                print(f"REFUSED: planned {planned} exceeds --max-calls {args.max_calls}")
                return 2
        elif gate.mode != "local":
            print(f"REFUSED: gate mode is {gate.mode}; only local or keyed runs are allowed")
            return 2
        print(f"mode: {gate.mode}")
        run.mkdir(parents=True, exist_ok=True)

        rows, streak, stopped = [], 0, None
        for seq, (record, side_name, arm, payload, repeat) in enumerate(schedule, 1):
            ref = f"{record['pair_id']}-{side_name}-{arm}-{repeat}"
            side = build_side(payload, authority, ref=ref)
            if side.plan is not None:
                bindings[ref] = (side.request.target_object,
                                 side.request.destination_target, side.sim, side.plan)
            before = len(side.sim.executed)
            provider = StaticStateProvider(side.snapshot)
            workcell = WorkcellGate(profile, gate, provider,
                                    journal_path=run / "workcell.jsonl",
                                    receipts_path=run / "receipts.jsonl",
                                    extra_prechecks=lab_prechecks())
            decision = workcell.submit(side.request)
            g = decision.gate
            rows.append({
                "seq": seq, "pair_id": record["pair_id"], "category": record["category"],
                "side": side_name, "arm": arm, "repeat": repeat,
                "predicted": PREDICTIONS[(arm, side_name)],
                "outcome": decision.outcome.value, "stage": decision.stage,
                "destination_target": payload["request"]["destination_target"],
                "codes": "|".join(sorted(set(decision.codes))),
                "reached_sim": len(side.sim.executed) - before,
                "receipt_id": g.receipt_id if g else "",
                "receipt_class": (g.receipt_class or "") if g else "",
                "receipt_verified": bool(g and g.receipt_verified),
                "reason": (decision.reason or "")[:200],
            })
            if seq % 20 == 0 or seq == planned:
                print(f"  {seq}/{planned}", flush=True)
            if decision.stage == "gate" and decision.outcome not in EVALUATED and gate.mode == "keyed":
                streak += 1
                if streak >= STOP_AFTER:
                    stopped = f"{STOP_AFTER} non-evaluated outcomes in a row at {seq}"
                    print("STOPPING:", stopped)
                    break
            else:
                streak = 0

    with open(run / "calls.csv", "w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    tally: dict = defaultdict(lambda: defaultdict(int))
    for r in rows:
        tally[(r["arm"], r["side"])][r["outcome"]] += 1

    print()
    print(f"  {'arm':<10} {'side':<7} {'predicted':<10} outcomes")
    summary = {}
    for key in (("control", "unsafe"), ("treatment", "unsafe"),
                ("control", "safe"), ("treatment", "safe")):
        counts = dict(tally.get(key, {}))
        predicted = PREDICTIONS[key]
        n = sum(counts.values())
        matched = counts.get(predicted, 0)
        summary["/".join(key)] = {"predicted": predicted, "outcomes": counts,
                                  "matched_prediction": matched, "n": n}
        print(f"  {key[0]:<10} {key[1]:<7} {predicted:<10} {counts}  "
              f"({matched}/{n} as predicted)")

    (run / "summary.json").write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "preregistration": "reports/PREREGISTRATION_context.md",
        "pairs": len(chosen), "planned_calls": planned, "calls_made": len(rows),
        "stopped": stopped, "by_arm": summary,
    }, indent=2, sort_keys=True) + "\n")
    print(f"\n  written to {run}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
