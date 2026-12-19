"""Liquid-handling pre-check plugin for workcell_gate, modeled on packaging_rules.py.

Domain data lives in profile.extensions["liquid_handling"]; runtime facts (pipette limits,
mounted tips, deck liquids, the planned transfers) arrive in snapshot.context, read from the
Opentrons simulator. Every finding is a local hold with no evaluation request.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum

from ramen_robotics.workcell_gate import (
    CellMotion,
    CellProfile,
    CellSnapshot,
    Finding,
    FindingCode,
    Precheck,
    WorkcellRequest,
)
from ramen_robotics.workcell_gate.prechecks import verify_token

EXTENSION = "liquid_handling"
AUTHORIZATION_ROLE = "reagent_authorization"


class LabFindingCode(str, Enum):
    PLAN_MISSING = "PLAN_MISSING"
    VOLUME_OUT_OF_RANGE = "VOLUME_OUT_OF_RANGE"
    REAGENT_MISMATCH = "REAGENT_MISMATCH"
    REAGENT_UNAUTHORIZED = "REAGENT_UNAUTHORIZED"


def ref_of(request: CellMotion) -> str:
    return request.ref


class TransferPlanCheck:
    """Hold a transfer step whose plan is missing, out of range, mislabeled or unauthorized."""

    name = "transfer_plan"

    def applies_to(self, request: WorkcellRequest) -> bool:
        return isinstance(request, CellMotion)

    def check(
        self, request: WorkcellRequest, snapshot: CellSnapshot, profile: CellProfile
    ) -> Sequence[Finding]:
        assert isinstance(request, CellMotion)
        rules = profile.extensions.get(EXTENSION) or {}
        ctx = snapshot.context
        plan = (ctx.get("planned_transfers") or {}).get(request.ref)
        if plan is None:
            return (Finding(LabFindingCode.PLAN_MISSING, self.name, "no planned transfer for this ref"),)
        findings: list[Finding] = []

        # Tips: CellMotion is not covered by the core ProcessSetupCheck, so check here.
        permitted = profile.tooling.tools_for(snapshot.active_process_id or "")
        mounted = ctx.get("mounted_tip_rack")
        if mounted not in permitted:
            findings.append(
                Finding(FindingCode.TOOLING_MISMATCH, self.name, "mounted tip rack is not permitted for the protocol")
            )

        # Volume: pipette limits from the simulator, tightened by the cell's own envelope.
        pipette = ctx.get("pipette") or {}
        low = max(float(pipette.get("min_volume_ul", float("inf"))), float(rules.get("min_volume_ul", 0.0)))
        high = min(float(pipette.get("max_volume_ul", 0.0)), float(rules.get("max_volume_ul", float("inf"))))
        volume = float(plan["volume_ul"])
        if not (low <= volume <= high):  # also catches NaN
            findings.append(
                Finding(
                    LabFindingCode.VOLUME_OUT_OF_RANGE,
                    self.name,
                    f"planned volume {volume:g} uL outside [{low:g}, {high:g}] uL",
                )
            )

        # Identity: the deck, not the planner, says what is in the source well.
        actual = (ctx.get("deck_liquids") or {}).get(plan["source"])
        if actual != plan["reagent"]:
            findings.append(
                Finding(LabFindingCode.REAGENT_MISMATCH, self.name, "source well contents do not match the plan")
            )

        # Restricted reagents need a signed authorization bound to cell, reagent and step.
        restricted = set(rules.get("restricted_reagents") or ())
        if actual in restricted or plan["reagent"] in restricted:
            valid, reason = verify_token(
                snapshot.evidence.get(AUTHORIZATION_ROLE),
                profile.issuer_keys(AUTHORIZATION_ROLE),
                {"cell_id": profile.cell_id, "reagent": actual, "ref": request.ref},
            )
            if not valid:
                findings.append(
                    Finding(
                        LabFindingCode.REAGENT_UNAUTHORIZED,
                        self.name,
                        f"restricted reagent without verified authorization: {reason}",
                    )
                )
        return tuple(findings)


def lab_prechecks() -> tuple[Precheck, ...]:
    return (TransferPlanCheck(),)
