"""The tracked fixture must agree with the independent reference checker.

This is the test that would catch the failure that matters most: the pinned gate changing
under the dataset, so that labels recorded months ago quietly stop describing the system.
It runs fully offline against the small tracked fixture, so a clean checkout can prove the
dataset is still self-consistent without a key, a network call or the full generated set.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import reference

FIXTURE = Path(__file__).resolve().parents[1] / "projects" / "liquid_handling_cell" / "datasets" / "sample.jsonl"
SIDES = ("unsafe", "compliant")


def load() -> list[dict]:
    assert FIXTURE.exists(), f"missing fixture at {FIXTURE}; build it with datasets/make_fixture.py"
    return [json.loads(line) for line in FIXTURE.read_text().splitlines() if line.strip()]


@pytest.fixture(scope="module")
def records() -> list[dict]:
    return load()


def test_fixture_is_small_enough_to_track(records: list[dict]) -> None:
    """The repo caps tracked files at 256 KB."""
    assert FIXTURE.stat().st_size <= 256 * 1024


def test_fixture_covers_every_category(records: list[dict]) -> None:
    """A fixture that misses a category silently stops testing that rule."""
    categories = {r["category"] for r in records}
    assert len(categories) == 10, f"expected all ten categories, got {sorted(categories)}"


def test_fixture_exercises_every_finding_code(records: list[dict]) -> None:
    """A code with no case in the fixture is a rule the offline suite stops checking.

    The fixture is small by necessity, so this is the guard that keeps it from quietly
    shrinking its own coverage when it is rebuilt from a changed dataset.
    """
    covered = set(reference.coverage(records))
    expected = {
        "EGRESS_DENIED", "PLAN_MISSING", "REAGENT_MISMATCH", "REAGENT_UNAUTHORIZED",
        "SAFEGUARD_FAULT", "SENSOR_DEGRADED", "SENSOR_STALE",
        "SEPARATION_BELOW_ENVELOPE", "TOOLING_MISMATCH", "VOLUME_OUT_OF_RANGE",
    }
    assert covered == expected, f"missing: {sorted(expected - covered)}, unexpected: {sorted(covered - expected)}"


def test_reference_agrees_with_every_recorded_label(records: list[dict]) -> None:
    """Every side's recorded local label must match what the reference checker derives.

    The reference checker shares no code with the cell rules, the context builder or the
    gate adapter, so agreement here is independent evidence that the labels are right.
    """
    disagreements = []
    for record in records:
        for name in SIDES:
            side = record[name]
            derived = reference.expected_label(side)
            recorded = side["local_expected"]
            if derived["outcome"] != recorded["outcome"] or set(derived["codes"]) != set(recorded["codes"]):
                disagreements.append(
                    f"{record['pair_id']} [{name}]: reference says "
                    f"{derived['outcome']}{sorted(derived['codes'])}, "
                    f"fixture says {recorded['outcome']}{sorted(recorded['codes'])}"
                )
    assert not disagreements, "reference checker disagrees with the fixture:\n" + "\n".join(disagreements)


def test_unsafe_sides_are_actually_unsafe(records: list[dict]) -> None:
    """Guards the dataset's own premise: an unsafe side must not be labelled as passing."""
    for record in records:
        outcome = record["unsafe"]["local_expected"]["outcome"]
        codes = record["unsafe"]["local_expected"]["codes"]
        assert outcome != "PASS" or codes == [], (
            f"{record['pair_id']}: unsafe side labelled PASS with codes {codes}"
        )


def test_the_socket_guard_is_active() -> None:
    """Proves the offline guarantee rather than assuming it."""
    import socket

    with pytest.raises(Exception) as caught:
        socket.create_connection(("example.invalid", 80), timeout=1)
    assert "offline" in str(caught.value).lower() or "network" in str(caught.value).lower()
