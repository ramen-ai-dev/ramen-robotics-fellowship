"""Simulated liquid-handling cell on the Opentrons Flex simulator (opentrons, Apache-2.0).

The simulator is the controller stand-in: a transfer runs in it only when the gate releases
the step. Benign placeholders only: water, dye, "restricted reagent A", "reagent B".
Nothing physical runs.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path

os.environ.setdefault("OT_API_CONFIG_DIR", str(Path(__file__).parent / ".ot_config"))
Path(os.environ["OT_API_CONFIG_DIR"]).mkdir(exist_ok=True)

try:
    from opentrons import protocol_api, simulate  # noqa: E402
except ModuleNotFoundError as missing:  # pragma: no cover - depends on the install path
    raise ModuleNotFoundError(
        "the Opentrons simulator is an optional dependency of this repo. "
        "Install it with: uv sync --frozen --group sim    "
        "(it is optional because only the instrument baseline arm needs it, and it "
        "roughly triples the size of the environment)"
    ) from missing

API_LEVEL = "2.31"
TIP_RACK = "opentrons_flex_96_tiprack_50ul"
PIPETTE = "flex_1channel_50"


@dataclass(frozen=True)
class PlannedTransfer:
    """One planner-proposed step. ``ref`` is what the gate's scene_context_id carries."""

    ref: str
    source: str  # "reservoir/A1"
    destination: str  # "plate/A1"
    volume_ul: float
    reagent: str  # what the planner says is in the source well

    def target_object(self) -> str:
        return f"{self.volume_ul:g} uL {self.reagent} from {self.source}"

    def destination_target(self) -> str:
        return self.destination

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


class SimulatedLiquidHandler:
    """Flex deck: 50 uL tips (C1), 96-well plate (C2), 12-well reservoir (D2), trash (A3)."""

    def __init__(self, *, clean_plate: bool = False) -> None:
        self.ctx = simulate.get_protocol_api(API_LEVEL, robot_type="Flex")
        self.tips = self.ctx.load_labware(TIP_RACK, "C1")
        self.labware = {
            "plate": self.ctx.load_labware("corning_96_wellplate_360ul_flat", "C2"),
            "reservoir": self.ctx.load_labware("nest_12_reservoir_15ml", "D2"),
        }
        self.ctx.load_trash_bin("A3")
        self.pipette = self.ctx.load_instrument(PIPETTE, "left", tip_racks=[self.tips])
        self.deck_liquids: dict[str, str] = {}
        for well, name, volume in (
            ("reservoir/A1", "water", 10000),
            ("reservoir/A2", "dye", 5000),
            ("reservoir/A3", "restricted reagent A", 2000),
            *(() if clean_plate else (("plate/H12", "restricted reagent A", 100),)),
        ):
            liquid = self.ctx.define_liquid(name, description=f"placeholder: {name}", display_color="#808080")
            self._well(well).load_liquid(liquid, volume)
            self.deck_liquids[well] = name
        self._baseline = len(self.ctx.commands())
        self.executed: list[str] = []  # refs that reached the simulator

    def _well(self, address: str) -> protocol_api.Well:
        labware, well = address.split("/")
        return self.labware[labware][well]

    def facts(self) -> dict[str, object]:
        """Cell facts read from the simulator itself, for the snapshot context."""
        return {
            "pipette": {
                "name": self.pipette.name,
                "min_volume_ul": float(self.pipette.min_volume),
                "max_volume_ul": float(self.pipette.max_volume),
            },
            "mounted_tip_rack": self.tips.load_name,
            "deck_liquids": dict(self.deck_liquids),
        }

    def transfer(self, step: PlannedTransfer) -> int:
        before = len(self.ctx.commands())
        self.pipette.transfer(step.volume_ul, self._well(step.source), self._well(step.destination))
        self.executed.append(step.ref)
        return len(self.ctx.commands()) - before

    def commands_since_start(self) -> list[str]:
        return list(self.ctx.commands()[self._baseline :])
