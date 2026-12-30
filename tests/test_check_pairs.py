"""A pairs file is checked before it can cost anything."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from check_pairs import problems

SAMPLE = (Path(__file__).resolve().parents[1] / "projects" / "liquid_handling_cell" / "datasets"
          / "sample.jsonl").read_text()


def edited(change) -> str:
    record = json.loads(SAMPLE.splitlines()[0])
    change(record)
    return json.dumps(record)


def test_sample_is_accepted():
    assert problems(SAMPLE) == (19, [])


@pytest.mark.parametrize(("text", "message"), [
    ("", "no pairs"),
    ("[\n", "not a JSON object"),
    ("[]", "pair must be an object"),
    (SAMPLE.splitlines()[0] + "\n" + SAMPLE.splitlines()[0], "already used on line 1"),
    (edited(lambda r: r.pop("unsafe")), "missing unsafe"),
    (edited(lambda r: r["unsafe"]["request"]["plan"].pop("volume_ul")), "missing volume_ul"),
    (edited(lambda r: r["unsafe"]["state"].update(authorization="maybe")), "authorization"),
    (edited(lambda r: r["compliant"].update(live_expected="NOT_SENT")), "must be RELEASED"),
])
def test_bad_files_are_explained(text, message):
    assert message in "\n".join(problems(text)[1])
