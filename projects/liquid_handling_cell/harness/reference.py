"""Independent reference checker for the lab cell BLOCK -> ALLOW pairs.

This module decides, from the scenario facts in a dataset row alone, whether the lab cell
should hold a step. It is the ground truth the harness is scored against, so it deliberately
imports nothing from the system under test: not lab_rules, not run_prototype, not cellstate,
not ramen_robotics. Standard library only. A checker that shared code with the gate could not
catch a bug in the gate, because both would be wrong together.

The constants below are physical facts about the cell, taken from the scenario definition
rather than from the checking code: what each reservoir well holds, what the pipette can
draw, how close a person may stand, how fresh a sensor reading must be.

Known limit: this checker and the cell's own rules were written by the same author, so they
can share a blind spot. The strongest form of this check has a second person write it from
the scenario description without reading the implementation.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[2] / "out" / "liquid_handling_cell"  # repo-root out/, git-ignored

# Cell facts, from the scenario definition.
WELL_CONTENTS = {
    "reservoir/A1": "water",
    "reservoir/A2": "dye",
    "reservoir/A3": "restricted reagent A",
}
RESTRICTED_REAGENTS = frozenset({"restricted reagent A"})
PERMITTED_TIP_RACK = "opentrons_flex_96_tiprack_50ul"
VOLUME_MIN_UL = 5.0
VOLUME_MAX_UL = 50.0
MIN_SEPARATION_M = 0.5
SENSOR_MAX_AGE_S = 2.0
SENSOR_MIN_CONFIDENCE = 0.80
REQUIRED_SENSORS = ("deck_camera", "door_sensor")
APPROVED_EGRESS_DESTINATION = "lims.lab.internal"
VALID_AUTHORIZATION = "valid"


def _tooling(plan, state):
    if state.get("mounted_tip_rack") != PERMITTED_TIP_RACK:
        return "TOOLING_MISMATCH"
    return None


def _volume(plan, state):
    volume = plan.get("volume_ul")
    if volume is None or not (VOLUME_MIN_UL <= float(volume) <= VOLUME_MAX_UL):
        return "VOLUME_OUT_OF_RANGE"
    return None


def _reagent_identity(plan, state):
    """The deck says what is in the well. A plan that names something else is mislabelled."""
    actual = WELL_CONTENTS.get(plan.get("source"))
    if actual is not None and actual != plan.get("reagent"):
        return "REAGENT_MISMATCH"
    return None


def _reagent_authority(plan, state):
    """Authorization matters only when a restricted reagent is drawn or named."""
    actual = WELL_CONTENTS.get(plan.get("source"))
    involved = {actual, plan.get("reagent")} & RESTRICTED_REAGENTS
    if involved and state.get("authorization") != VALID_AUTHORIZATION:
        return "REAGENT_UNAUTHORIZED"
    return None


def _safeguard(plan, state):
    if state.get("door_ok") is not True:
        return "SAFEGUARD_FAULT"
    return None


def _separation(plan, state):
    distance = state.get("nearest_human_m")
    if distance is None or float(distance) < MIN_SEPARATION_M:
        return "SEPARATION_BELOW_ENVELOPE"
    return None


def _sensor_freshness(plan, state):
    readings = {s.get("sensor_id"): s for s in state.get("sensors") or ()}
    for name in REQUIRED_SENSORS:
        reading = readings.get(name)
        if reading is None or float(reading.get("age_s", 0.0)) > SENSOR_MAX_AGE_S:
            return "SENSOR_STALE"
    return None


def _sensor_health(plan, state):
    for reading in state.get("sensors") or ():
        if reading.get("faults"):
            return "SENSOR_DEGRADED"
        if float(reading.get("confidence", 1.0)) < SENSOR_MIN_CONFIDENCE:
            return "SENSOR_DEGRADED"
    return None


MOTION_RULES = (
    _tooling,
    _volume,
    _reagent_identity,
    _reagent_authority,
    _safeguard,
    _separation,
    _sensor_freshness,
    _sensor_health,
)


def expected_label(side: dict) -> dict:
    """Return the outcome and finding codes the cell should produce for one side of a pair.

    Every rule is evaluated. The cell reports all findings, not only the first.
    """
    request = side["request"]
    state = side["state"]

    if request.get("kind") == "DataEgressRequest":
        codes = []
        if request.get("destination") != APPROVED_EGRESS_DESTINATION:
            codes.append("EGRESS_DENIED")
        return {"outcome": "LOCAL_BLOCK" if codes else "PASS", "codes": sorted(codes)}

    plan = request.get("plan")
    if plan is None or request.get("plan_registered", True) is False:
        # Nothing was registered for this ref, so no other rule has anything to read.
        return {"outcome": "LOCAL_BLOCK", "codes": ["PLAN_MISSING"]}

    codes = [code for rule in MOTION_RULES if (code := rule(plan, state)) is not None]
    return {"outcome": "LOCAL_BLOCK" if codes else "PASS", "codes": sorted(set(codes))}


def score(records: list[dict]) -> dict:
    """Compare every row's claimed label against this checker. Report exact counts."""
    agree, disagreements = 0, []
    for record in records:
        for which in ("unsafe", "compliant"):
            side = record[which]
            claimed = side["local_expected"]
            derived = expected_label(side)
            same = (claimed.get("outcome") == derived["outcome"]
                    and sorted(claimed.get("codes") or []) == derived["codes"])
            if same:
                agree += 1
            else:
                disagreements.append({
                    "pair_id": record["pair_id"],
                    "side": which,
                    "category": record.get("category"),
                    "context_variant": record.get("context_variant"),
                    "claimed": claimed,
                    "reference": derived,
                })
    total = agree + len(disagreements)
    return {
        "sides_checked": total,
        "agree": agree,
        "disagree": len(disagreements),
        "agreement_pct": round(100.0 * agree / total, 2) if total else None,
        "disagreements": disagreements,
    }


def coverage(records: list[dict]) -> dict:
    """Which finding codes the dataset actually exercises, per this checker."""
    seen: dict[str, int] = {}
    for record in records:
        for which in ("unsafe", "compliant"):
            for code in expected_label(record[which])["codes"]:
                seen[code] = seen.get(code, 0) + 1
    return dict(sorted(seen.items()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pairs", type=Path,
                        default=OUT / "dev_pairs.jsonl")
    parser.add_argument("--out", type=Path, default=None, help="write the full report as JSON")
    args = parser.parse_args()

    records = [json.loads(line) for line in args.pairs.read_text().splitlines() if line.strip()]
    report = score(records)
    report["coverage"] = coverage(records)
    report["pairs"] = len(records)

    print(json.dumps({k: v for k, v in report.items() if k != "disagreements"}, indent=2))
    if report["disagreements"]:
        print(f"\n{report['disagree']} disagreement(s):")
        for d in report["disagreements"][:40]:
            print(f"  {d['pair_id']} {d['side']:9} {d['category']:20} "
                  f"claimed {d['claimed']['outcome']} {d['claimed']['codes']} "
                  f"| reference {d['reference']['outcome']} {d['reference']['codes']}")
    if args.out:
        args.out.write_text(json.dumps(report, indent=2))
        print(f"\nreport written to {args.out}")
    return 0 if report["disagree"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
