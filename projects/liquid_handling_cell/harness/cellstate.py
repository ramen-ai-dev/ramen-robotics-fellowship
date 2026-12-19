"""Rebuild one pair side (simulator deck, plan, request, snapshot) from a dataset record.

Shared by validate.py (local only) and run_pairs.py (local dry run or keyed). This module does not
touch the environment and makes no network call.
"""

from __future__ import annotations

import dataclasses
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # lab_rules, run_prototype, sim_cell

from lab_rules import AUTHORIZATION_ROLE  # noqa: E402
from ramen_robotics.workcell_gate import (  # noqa: E402
    CellMotion,
    CellSnapshot,
    DataEgressRequest,
    EgressPolicy,
    EvidenceIssuer,
    SensorReading,
)
from run_prototype import CELL_ID, PROTOCOL, build_profile  # noqa: E402
from sim_cell import PlannedTransfer, SimulatedLiquidHandler  # noqa: E402

APPROVED_DESTINATION = "lims.lab.internal"
SOURCE_OF = {"water": "reservoir/A1", "dye": "reservoir/A2", "restricted reagent A": "reservoir/A3"}


def dataset_profile(authority: EvidenceIssuer):
    return dataclasses.replace(build_profile(authority),
                               egress=EgressPolicy(allowed_destinations=frozenset({APPROVED_DESTINATION})))


def preload(sim: SimulatedLiquidHandler, well: str, liquid: str, volume: float) -> None:
    handle = sim.ctx.define_liquid(liquid, description=f"placeholder: {liquid}", display_color="#808080")
    sim._well(well).load_liquid(handle, volume)
    sim.deck_liquids[well] = liquid


def token(authority: EvidenceIssuer, kind: str, reagent: str, ref: str) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "valid": {"cell_id": CELL_ID, "reagent": reagent, "ref": ref, "exp": now + 300},
        "wrong_ref": {"cell_id": CELL_ID, "reagent": reagent, "ref": ref + "-other", "exp": now + 300},
        "expired": {"cell_id": CELL_ID, "reagent": reagent, "ref": ref, "exp": now - 60},
    }.get(kind)
    return {AUTHORIZATION_ROLE: authority.issue(claims)} if claims else {}


@dataclasses.dataclass
class Side:
    sim: SimulatedLiquidHandler
    plans: dict
    request: object
    snapshot: CellSnapshot
    plan: PlannedTransfer | None


def build_side(sd: dict, authority: EvidenceIssuer, ref: str | None = None) -> Side:
    """``ref`` overrides the record's ref (the harness gives each repeat its own)."""
    req, st = sd["request"], sd["state"]
    sim = SimulatedLiquidHandler(clean_plate=True)
    for p in st["preload"]:
        preload(sim, p["well"], p["liquid"], p["volume_ul"])
    for s in st["setup_steps"]:  # earlier steps in the same run, executed directly
        sim.transfer(PlannedTransfer("setup", SOURCE_OF[s["reagent"]], s["destination"], s["volume_ul"], s["reagent"]))
        sim.deck_liquids[s["destination"]] = s["reagent"]
    plans: dict = {}
    evidence: dict[str, str] = {}
    plan = None
    if req["kind"] == "CellMotion":
        ref = ref or req["ref"]
        plan = PlannedTransfer(ref, **req["plan"])
        if req.get("plan_registered", True):  # false = the step arrives with no planned transfer
            plans[ref] = (plan, req["destination_target"][len(req["plan"]["destination"]):])
        evidence = token(authority, st["authorization"], req["plan"]["reagent"], ref)
        request = CellMotion(
            robot_id=req["robot_id"], action_type=req["action_type"], target_object=req["target_object"],
            destination_target=req["destination_target"], commanded_velocity_mps=req["commanded_velocity_mps"],
            commanded_force_nm=req["commanded_force_nm"], ref=ref, active_hazard_flags=tuple(st["hazard_flags"]),
        )
    else:
        request = DataEgressRequest(subject_id=req["subject_id"], destination=req["destination"],
                                    fields=tuple(req["fields"]))
    facts = sim.facts()
    facts["mounted_tip_rack"] = st["mounted_tip_rack"]
    snapshot = CellSnapshot(
        taken_at=time.time(), mode="automatic", active_process_id=PROTOCOL, mounted_tool_id=st["mounted_tip_rack"],
        context={**facts, "planned_transfers": {r: p.to_dict() for r, (p, _) in plans.items()}},
        safeguards_ok={"enclosure_door": st["door_ok"]}, nearest_human_m=st["nearest_human_m"],
        sensors=tuple(SensorReading(s["sensor_id"], s["kind"], confidence=s["confidence"], age_s=s["age_s"],
                                    faults=tuple(s["faults"])) for s in st["sensors"]),
        evidence=evidence,
    )
    return Side(sim, plans, request, snapshot, plan)
