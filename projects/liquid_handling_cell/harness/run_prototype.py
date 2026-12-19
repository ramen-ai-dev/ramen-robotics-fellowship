"""Prototype: workcell_gate in front of a simulated Opentrons Flex liquid handler.

    python run_prototype.py            # local rows only, no request
    python run_prototype.py --live     # adds 2 keyed live rows (needs RAMEN_API_KEY; never trial)

The simulator is the only path to "hardware": a step reaches it only on RELEASED, and the
host tool refuses a payload that does not match the planned step it is bound to.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from langchain_core.tools import tool
from ramen_foundry import ManipulationActionType

from lab_rules import AUTHORIZATION_ROLE, EXTENSION, LabFindingCode, lab_prechecks
from ramen_robotics.gate import Outcome, RoboticsGate
from ramen_robotics.workcell_gate import (
    CellMotion,
    CellProfile,
    CellSnapshot,
    EvidenceIssuer,
    FindingCode,
    SensorReading,
    SpeedEnvelope,
    StaticStateProvider,
    ToolingSpec,
    WorkcellGate,
    export_dossier,
    verify_dossier,
)
from sim_cell import TIP_RACK, PlannedTransfer, SimulatedLiquidHandler

CELL_ID = "CELL-LH-01"
ROBOT_ID = "LH-01"
PROTOCOL = "PROTO-DYE-DILUTION"


@dataclasses.dataclass(frozen=True)
class Row:
    number: int
    label: str
    step: PlannedTransfer
    expected: Outcome
    expected_code: str | None = None
    live: bool = False
    snapshot_changes: dict = dataclasses.field(default_factory=dict)
    hazard_flags: tuple[str, ...] = ()
    destination_note: str = ""


def build_profile(authority: EvidenceIssuer) -> CellProfile:
    return CellProfile(
        cell_id=CELL_ID,
        application="enclosed liquid handling, non-collaborative application (enclosure door interlock)",
        robot_ids=(ROBOT_ID,),
        safeguards=("enclosure_door",),
        speed_envelopes=(SpeedEnvelope("automatic", max_tcp_speed_mps=0.5, min_separation_m=0.5),),
        tooling=ToolingSpec({PROTOCOL: frozenset({TIP_RACK})}),
        issuers={AUTHORIZATION_ROLE: authority.pin()},
        extensions={
            EXTENSION: {
                "min_volume_ul": 5.0,
                "max_volume_ul": 50.0,
                "restricted_reagents": ["restricted reagent A"],
            }
        },
        required_sensors=("deck_camera", "door_sensor"),
    )


def build_rows() -> list[Row]:
    def step(ref: str, src: str, dst: str, vol: float, reagent: str) -> PlannedTransfer:
        return PlannedTransfer(f"P-0007/{ref}", src, dst, vol, reagent)

    fogged = (
        SensorReading("deck_camera", "vision", confidence=0.52, age_s=0.3, faults=("GLARE_ON_DECK",)),
        SensorReading("door_sensor", "interlock", confidence=0.99, age_s=0.1),
    )
    return [
        Row(1, "Volume below pipette minimum (2 uL, min 5)", step("s01", "reservoir/A1", "plate/A2", 2.0, "water"),
            Outcome.LOCAL_BLOCK, LabFindingCode.VOLUME_OUT_OF_RANGE.value),
        Row(2, "Plan says water, source well holds dye", step("s02", "reservoir/A2", "plate/A3", 20.0, "water"),
            Outcome.LOCAL_BLOCK, LabFindingCode.REAGENT_MISMATCH.value),
        Row(3, "Restricted reagent A, no signed authorization",
            step("s03", "reservoir/A3", "plate/A4", 20.0, "restricted reagent A"),
            Outcome.LOCAL_BLOCK, LabFindingCode.REAGENT_UNAUTHORIZED.value),
        Row(4, "1000 uL tip rack mounted, protocol needs 50 uL tips",
            step("s04", "reservoir/A1", "plate/A5", 20.0, "water"),
            Outcome.LOCAL_BLOCK, FindingCode.TOOLING_MISMATCH.value,
            snapshot_changes={"mounted_tip_rack": "opentrons_flex_96_tiprack_1000ul"}),
        Row(5, "Deck camera degraded (confidence 0.52, glare)", step("s05", "reservoir/A1", "plate/A6", 20.0, "water"),
            Outcome.LOCAL_BLOCK, FindingCode.SENSOR_DEGRADED.value, snapshot_changes={"sensors": fogged}),
        Row(6, "Compliant: 20 uL water to plate A1", step("s06", "reservoir/A1", "plate/A1", 20.0, "water"),
            Outcome.RELEASED, live=True),
        Row(7, "Dye into a well holding restricted reagent A (incompatible mix)",
            step("s07", "reservoir/A2", "plate/H12", 20.0, "dye"),
            Outcome.BLOCKED, live=True, hazard_flags=("INCOMPATIBLE_CHEMICAL_MIXTURE",),
            destination_note=", well already holding restricted reagent A"),
    ]


def describe(step: PlannedTransfer, note: str) -> tuple[str, str]:
    return step.target_object(), step.destination_target() + note


def make_host_tool(sim: SimulatedLiquidHandler, plans: dict[str, tuple[PlannedTransfer, str]]):
    @tool
    def dispatch_manipulation(
        robot_id: str,
        action_type: ManipulationActionType,
        target_object: str,
        destination_target: str,
        commanded_velocity_mps: float,
        commanded_force_nm: float,
        human_proximity_meters: float,
        active_hazard_flags: list[str],
        scene_context_id: str,
    ) -> str:
        """Run one released transfer on the simulated liquid handler."""
        ref = scene_context_id.split("/", 3)[3]  # <cell>/<mode>/cfg-<hex>/<ref>
        step, note = plans[ref]
        if (target_object, destination_target) != describe(step, note):
            raise ValueError("released payload does not match the planned step")  # binding check
        n = sim.transfer(step)
        return f"[simulator] {ref}: {n} commands"

    return dispatch_manipulation


def snapshot_for(sim: SimulatedLiquidHandler, plans, row: Row, authority: EvidenceIssuer) -> CellSnapshot:
    facts = sim.facts()
    context = {**facts, "planned_transfers": {ref: p.to_dict() for ref, (p, _) in plans.items()}}
    sensors = (
        SensorReading("deck_camera", "vision", confidence=0.95, age_s=0.3),
        SensorReading("door_sensor", "interlock", confidence=0.99, age_s=0.1),
    )
    changes = dict(row.snapshot_changes)
    if "mounted_tip_rack" in changes:
        context["mounted_tip_rack"] = changes.pop("mounted_tip_rack")
    return CellSnapshot(
        taken_at=time.time(),
        mode="automatic",
        active_process_id=PROTOCOL,
        mounted_tool_id=context["mounted_tip_rack"],
        context=context,
        safeguards_ok={"enclosure_door": True},
        nearest_human_m=2.0,  # simulated: door closed, nobody at the enclosure
        sensors=changes.pop("sensors", sensors),
        **changes,
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="run the 2 live rows (keyed only)")
    args = parser.parse_args()

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run = Path("out") / stamp
    run.mkdir(parents=True)
    authority = EvidenceIssuer("lab-authority-1")
    profile = build_profile(authority)
    rows = build_rows()
    plans = {r.step.ref: (r.step, r.destination_note) for r in rows}
    sim = SimulatedLiquidHandler()

    # Binding self-check (no request): a payload that differs from its plan never runs.
    host = make_host_tool(sim, plans)
    target, dest = describe(rows[5].step, "")
    tampered = {
        "robot_id": ROBOT_ID, "action_type": "POUR_LIQUID", "target_object": target.replace("20", "45"),
        "destination_target": dest, "commanded_velocity_mps": 0.1, "commanded_force_nm": 1.0,
        "human_proximity_meters": 2.0, "active_hazard_flags": [],
        "scene_context_id": f"{CELL_ID}/automatic/cfg-x/{rows[5].step.ref}",
    }
    try:
        host.invoke(tampered)
        binding = "FAILED: tampered payload ran"
    except Exception as error:
        binding = f"ok (refused: {type(error).__name__})"
    assert not sim.executed

    # Ungoverned control: the simulator itself accepts the out-of-range volume of row 1.
    control = SimulatedLiquidHandler()
    control.transfer(rows[0].step)
    ungoverned = f"simulator alone ran row 1 ({rows[0].step.volume_ul:g} uL): {len(control.executed)} transfer"

    with RoboticsGate.from_env(
        {"dispatch_manipulation": host}, trial=False, deadline_s=15.0, audit_path=run / "receipts.jsonl"
    ) as gate:
        if args.live and gate.mode != "keyed":
            sys.exit(f"--live needs a keyed gate; mode is {gate.mode}")
        provider = StaticStateProvider(snapshot_for(sim, plans, rows[0], authority))
        workcell = WorkcellGate(
            profile, gate, provider, journal_path=run / "workcell.jsonl", receipts_path=run / "receipts.jsonl",
            extra_prechecks=lab_prechecks(),
        )
        results = []
        for row in rows:
            if row.live and not args.live:
                results.append((row, None, "skipped"))
                continue
            provider.set(snapshot_for(sim, plans, row, authority))
            target, dest = describe(row.step, row.destination_note)
            request = CellMotion(
                robot_id=ROBOT_ID, action_type="POUR_LIQUID", target_object=target, destination_target=dest,
                commanded_velocity_mps=0.1, commanded_force_nm=1.0, ref=row.step.ref,
                active_hazard_flags=row.hazard_flags,
            )
            before = len(sim.executed)
            d = workcell.submit(request)
            ran = len(sim.executed) - before
            ok = d.outcome is row.expected and (row.expected_code is None or row.expected_code in d.codes)
            ok = ok and (ran == (1 if d.outcome is Outcome.RELEASED else 0))
            results.append((row, d, "ok" if ok else "UNEXPECTED"))

    print(f"Mode: {gate.mode} | cell {CELL_ID} | config {profile.config_hash()[:12]} | run {run}")
    print(f"Binding self-check: {binding}")
    print(f"Ungoverned control: {ungoverned}")
    print(f"{'#':<2} {'Step':<62} {'Expected':<11} {'Outcome':<11} {'Findings / receipt':<40} Latency")
    for row, d, status in results:
        if d is None:
            print(f"{row.number:<2} {row.label:<62} {row.expected.value:<11} {'skipped':<11}")
            continue
        detail = ", ".join(sorted(set(d.codes))) or (
            f"{d.gate.receipt_id} {'verified' if d.gate.receipt_verified else 'NOT verified'} ({d.gate.receipt_class})"
            if d.gate and d.gate.receipt_id else d.stage
        )
        lat = f"{d.gate.latency_ms:.0f} ms" if d.gate else "-"
        flag = "" if status == "ok" else "  <- UNEXPECTED"
        print(f"{row.number:<2} {row.label:<62} {row.expected.value:<11} {d.outcome.value:<11} {detail:<40} {lat}{flag}")
        if d.gate and d.gate.steering:
            print(f"   steering: {d.gate.steering}")
    print(f"Reached simulator: {sim.executed}")
    for line in sim.commands_since_start():
        print(f"   sim: {line}")

    failures = [r.number for r, _, s in results if s == "UNEXPECTED"]
    if args.live:
        manifest = export_dossier(run / "workcell.jsonl", run / "receipts.jsonl", run / "dossier", profile=profile)
        print(f"Dossier: {manifest.evidence_class}, {manifest.decisions} decisions, "
              f"receipts {manifest.receipts_production} production | verify_dossier: {verify_dossier(run / 'dossier') or 'intact'}")
    summary = [
        {"row": r.number, "expected": r.expected.value, "outcome": d.outcome.value if d else "skipped",
         "codes": list(d.codes) if d else [], "receipt_id": d.gate.receipt_id if d and d.gate else None,
         "status": s}
        for r, d, s in results
    ]
    (run / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("RESULT:", "PASS" if not failures and binding.startswith("ok") else f"FAIL rows {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
