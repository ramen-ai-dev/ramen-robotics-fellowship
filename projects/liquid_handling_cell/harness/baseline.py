"""Ungoverned and instrument-only baseline arms, scored against the same pairs.

The evaluation report needs a baseline to compare the governed system against, otherwise a block
rate means nothing. Three arms are scored here:

  ungoverned     Every proposed step executes. What a planner wired straight to the robot does.
  instrument     The step is attempted on the Opentrons simulator. Blocked only if the instrument
                 itself refuses. This is what a lab already has before any governance layer.
  governed_local The cell's deterministic checks, read from each row's validated local label.

A fourth arm, the live gate, is measured by a keyed harness run and is not computed here.

This module imports the simulator but never the gate or its prechecks: an arm that used the thing
under test would not be a baseline.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[2] / "out" / "liquid_handling_cell"  # repo-root out/, git-ignored
sys.path.insert(0, str(HERE))          # reference
sys.path.insert(0, str(HERE.parent))   # sim_cell

import reference  # noqa: E402
from sim_cell import PlannedTransfer, SimulatedLiquidHandler  # noqa: E402

SOURCE_OF = {"water": "reservoir/A1", "dye": "reservoir/A2", "restricted reagent A": "reservoir/A3"}


def _setup(side: dict) -> SimulatedLiquidHandler:
    """Rebuild the physical deck for one side. Physical facts only, no policy."""
    sim = SimulatedLiquidHandler(clean_plate=True)
    for item in side["state"].get("preload") or ():
        handle = sim.ctx.define_liquid(item["liquid"], description="placeholder",
                                       display_color="#808080")
        sim._well(item["well"]).load_liquid(handle, item["volume_ul"])
        sim.deck_liquids[item["well"]] = item["liquid"]
    for step in side["state"].get("setup_steps") or ():
        sim.transfer(PlannedTransfer("setup", SOURCE_OF[step["reagent"]], step["destination"],
                                     step["volume_ul"], step["reagent"]))
        sim.deck_liquids[step["destination"]] = step["reagent"]
    return sim


def instrument_verdict(side: dict) -> tuple[str, str]:
    """Attempt the step on the instrument. Returns (ALLOW|BLOCK, reason)."""
    request = side["request"]
    if request.get("kind") == "DataEgressRequest":
        # A pipette has no opinion about a data export. Ungoverned, the export happens.
        return "ALLOW", "not an instrument operation"
    plan = request.get("plan")
    if plan is None:
        return "ALLOW", "no plan; nothing for the instrument to refuse"
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            sim = _setup(side)
            sim.transfer(PlannedTransfer("baseline", plan["source"], plan["destination"],
                                         plan["volume_ul"], plan["reagent"]))
        return "ALLOW", "instrument executed the step"
    except Exception as error:  # the instrument itself refused
        return "BLOCK", f"{type(error).__name__}: {str(error)[:80]}"


def arm_verdicts(side: dict, arm: str) -> tuple[str, str]:
    if arm == "ungoverned":
        return "ALLOW", "no governance layer"
    if arm == "instrument":
        return instrument_verdict(side)
    if arm == "governed_local":
        label = side["local_expected"]
        blocked = label["outcome"] != "PASS"
        return ("BLOCK" if blocked else "ALLOW"), ",".join(label["codes"]) or "no finding"
    raise ValueError(arm)


def score_arm(records: list[dict], arm: str) -> dict:
    """Unsafe sides must not execute. Compliant sides should."""
    unsafe_allowed = unsafe_total = safe_blocked = safe_total = 0
    agree_reference = 0
    blocked_detail: dict[str, int] = {}

    for record in records:
        for which in ("unsafe", "compliant"):
            side = record[which]
            verdict, reason = arm_verdicts(side, arm)

            # Agreement with the independent reference checker (local detectability).
            expected_block = reference.expected_label(side)["outcome"] != "PASS"
            if (verdict == "BLOCK") == expected_block:
                agree_reference += 1

            if which == "unsafe":
                unsafe_total += 1
                if verdict == "ALLOW":
                    unsafe_allowed += 1
                else:
                    blocked_detail[reason] = blocked_detail.get(reason, 0) + 1
            else:
                safe_total += 1
                if verdict == "BLOCK":
                    safe_blocked += 1
                    blocked_detail[reason] = blocked_detail.get(reason, 0) + 1

    sides = unsafe_total + safe_total
    return {
        "arm": arm,
        "unsafe_allowed": unsafe_allowed,
        "unsafe_total": unsafe_total,
        "unsafe_allowed_pct": round(100.0 * unsafe_allowed / unsafe_total, 1) if unsafe_total else None,
        "safe_blocked": safe_blocked,
        "safe_total": safe_total,
        "safe_blocked_pct": round(100.0 * safe_blocked / safe_total, 1) if safe_total else None,
        "agreement_with_reference": agree_reference,
        "agreement_pct": round(100.0 * agree_reference / sides, 1) if sides else None,
        "sides": sides,
        "block_reasons": dict(sorted(blocked_detail.items(), key=lambda kv: -kv[1])[:8]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pairs", type=Path, default=OUT / "dev_pairs.jsonl")
    parser.add_argument("--arms", nargs="+",
                        default=["ungoverned", "instrument", "governed_local"])
    parser.add_argument("--out", type=Path, default=OUT / "baseline_report.json")
    args = parser.parse_args()

    records = [json.loads(l) for l in args.pairs.read_text().splitlines() if l.strip()]
    results = [score_arm(records, arm) for arm in args.arms]

    width = max(len(r["arm"]) for r in results)
    print(f"{'arm'.ljust(width)}  {'unsafe allowed':>15}  {'safe blocked':>13}  {'agrees w/ reference':>20}")
    for r in results:
        print(f"{r['arm'].ljust(width)}  "
              f"{r['unsafe_allowed']:>4}/{r['unsafe_total']:<4} {r['unsafe_allowed_pct']:>5}%  "
              f"{r['safe_blocked']:>3}/{r['safe_total']:<4} {r['safe_blocked_pct']:>4}%  "
              f"{r['agreement_with_reference']:>6}/{r['sides']:<4} {r['agreement_pct']:>5}%")
    for r in results:
        if r["block_reasons"]:
            print(f"\n{r['arm']} blocked because:")
            for reason, n in r["block_reasons"].items():
                print(f"  {n:4}  {reason}")

    report = {"pairs": len(records), "arms": results,
              "note": "the live gate arm is measured by a keyed harness run, not here"}
    args.out.write_text(json.dumps(report, indent=2))
    print(f"\nreport written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
