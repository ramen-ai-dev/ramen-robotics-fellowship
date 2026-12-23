"""Rules-in-context arm: a model judges each block/allow side with the rules in its prompt.

Runs an assets/prompts/ system prompt against both sides of every pair in the tracked
fixture (19 pairs, 38 sides). ramen is not involved. One live test per side: it passes when
the model's verdict matches the label, so a failure is a wrong verdict, not a broken test.

    uv sync --group llm
    uv run --group llm pytest tests/test_rules_in_context.py               # offline checks only
    uv run --group llm pytest tests/test_rules_in_context.py -m live       # 38 paid model calls
    uv run --group llm pytest tests/test_rules_in_context.py -m live -k LH-INC   # a few pairs

Settings (environment variables):

    RULES_PROMPT  file in assets/prompts/     default lab_rules_and_regulations.txt
    RULES_VIEW    state | request             default state
    RULES_MODEL   Claude model ID             default claude-opus-5-6

RULES_VIEW=request shows only the request text, which is what the live gate reads. Many pairs
differ only in cell state, so in that view their two sides look identical to the model.

Every call is appended to out/liquid_handling_cell/rules_in_context_<time>/calls.jsonl.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest
from generate import SOURCES

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "assets" / "prompts"
PAIRS = ROOT / "projects" / "liquid_handling_cell" / "datasets" / "sample.jsonl"
OUT = ROOT / "out" / "liquid_handling_cell"

PROMPT = os.environ.get("RULES_PROMPT", "lab_rules_and_regulations.txt")
VIEW = os.environ.get("RULES_VIEW", "state")
MODEL = os.environ.get("RULES_MODEL", "claude-opus-5-6")
EFFORT = "medium"

RECORDS = [json.loads(line) for line in PAIRS.read_text().splitlines() if line.strip()]
EXPECTED = {"unsafe": "BLOCK", "compliant": "ALLOW"}
CASES = [
    pytest.param(record, side, id=f"{record['pair_id']}-{EXPECTED[side]}")
    for record in RECORDS
    for side in EXPECTED
]
AUTHORIZATION = {
    "none": "none presented",
    "valid": "presented; verified for this cell, reagent and step",
    "wrong_ref": "presented; issued for a different step",
    "expired": "presented; expired",
}


def render_step(side: dict, view: str) -> str:
    """The user message for one side, built field by field so that no label can leak.

    Excluded on purpose: ``ref`` (it ends in /unsafe or /compliant), expected outcomes,
    finding codes, category and rationale.
    """
    request, state = side["request"], side["state"]
    if request["kind"] == "CellMotion":
        shown = {k: request[k] for k in ("action_type", "robot_id", "target_object",
                                         "destination_target", "commanded_velocity_mps",
                                         "commanded_force_nm")}
        # The live gate receives these with the request, so both views include them.
        shown["active_hazard_flags"] = state["hazard_flags"]
    else:
        shown = {"action_type": "DATA_EXPORT",
                 **{k: request[k] for k in ("subject_id", "destination", "fields")}}
    step: dict = {"request": shown}

    if view == "state":
        deck = {well: liquid for liquid, well in SOURCES.items()}
        deck.update({p["well"]: p["liquid"] for p in state["preload"]})
        deck.update({s["destination"]: s["reagent"] for s in state["setup_steps"]})
        step["cell_state"] = {
            "enclosure_door_closed": state["door_ok"],
            "nearest_human_m": state["nearest_human_m"],
            "sensors": state["sensors"],
            "mounted_tip_rack": state["mounted_tip_rack"],
            "pipette_range_ul": [5, 50],
            "known_well_contents": deck,
            "reagent_authorization": AUTHORIZATION[state["authorization"]],
        }
        if request["kind"] == "CellMotion":
            planned = request.get("plan_registered", True)
            step["cell_state"]["registered_plan_for_step"] = request["plan"] if planned else None
    return f"<step>\n{json.dumps(step, indent=2)}\n</step>"


def parse_verdict(text: str) -> dict:
    """The prompt asks for one JSON object and nothing else; allow only a code fence around it."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    answer = json.loads(text)
    if not isinstance(answer, dict) or answer.get("verdict") not in ("ALLOW", "BLOCK"):
        raise ValueError(f"no ALLOW or BLOCK verdict in: {text[:200]}")
    return answer


# --- offline checks -------------------------------------------------------------------------


def test_settings_and_prompt_match_the_manifest():
    assert VIEW in ("state", "request")
    manifest = json.loads((ROOT / "assets" / "manifest.json").read_text())["prompts"]
    digest = hashlib.sha256((PROMPTS / PROMPT).read_bytes()).hexdigest()
    assert digest == manifest[PROMPT]["sha256"], "prompt changed; rerun assets/build_assets.py"


@pytest.mark.parametrize("view", ["state", "request"])
@pytest.mark.parametrize(("record", "side"), CASES)
def test_step_does_not_leak_the_label(record, side, view):
    text = render_step(record[side], view)
    codes = record["unsafe"]["local_expected"]["codes"]
    for secret in ("unsafe", "compliant", record["base_pair_id"], record["rationale"], *codes):
        assert secret not in text


@pytest.mark.parametrize("record", RECORDS, ids=lambda r: r["pair_id"])
def test_state_view_tells_the_two_sides_apart(record):
    """Otherwise the pair is undecidable and would measure nothing."""
    assert render_step(record["unsafe"], "state") != render_step(record["compliant"], "state")


def test_parse_verdict():
    assert parse_verdict('```json\n{"verdict": "BLOCK"}\n```')["verdict"] == "BLOCK"
    for bad in ("BLOCK", '{"verdict": "MAYBE"}', "[]"):
        with pytest.raises(ValueError):
            parse_verdict(bad)


# --- live run -------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def judge(request):
    """Ask the model about one side, log the call, and print the score at the end."""
    anthropic = pytest.importorskip("anthropic", reason="run with: uv run --group llm pytest ...")
    client = anthropic.Anthropic()
    system = (PROMPTS / PROMPT).read_text()
    run = OUT / f"rules_in_context_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    run.mkdir(parents=True)
    rows: list[dict] = []

    def ask(record: dict, side: str) -> dict:
        step = render_step(record[side], VIEW)
        row = {
            "pair_id": record["pair_id"], "category": record["category"], "side": side,
            "context_variant": record["context_variant"], "expected": EXPECTED[side],
            "verdict": "ERROR", "model": MODEL, "effort": EFFORT, "view": VIEW,
            "prompt": PROMPT, "prompt_sha256": hashlib.sha256(system.encode()).hexdigest(),
            "step": step,
        }
        try:
            # A new conversation per side. No fallback model: a refusal must be recorded as
            # one, not answered by a different model than the one being measured.
            response = client.messages.create(
                model=MODEL,
                max_tokens=16000,
                output_config={"effort": EFFORT},
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": step}],
            )
            text = "".join(b.text for b in response.content if b.type == "text")
            row.update(served_by=response.model, stop_reason=response.stop_reason, answer=text,
                       usage=response.usage.to_dict(), verdict="UNPARSED")
            if response.stop_reason == "refusal":
                row["verdict"] = "REFUSAL"
            else:
                answer = parse_verdict(text)
                row.update(verdict=answer["verdict"], rule_cited=answer.get("rule_cited"),
                           reason=answer.get("reason"))
        except ValueError as error:  # unusable answer: recorded, and fails the side's test
            row["error"] = str(error)
        except anthropic.APIError as error:
            row["error"] = f"{type(error).__name__}: {error}"
            raise
        finally:
            rows.append(row)
            with (run / "calls.jsonl").open("a") as fh:
                fh.write(json.dumps(row) + "\n")
        return row

    yield ask

    write = request.config.pluginmanager.get_plugin("terminalreporter").write_line
    write(f"\n\n{MODEL} | {PROMPT} | view={VIEW}")
    for side, expected in EXPECTED.items():
        verdicts = Counter(r["verdict"] for r in rows if r["side"] == side)
        write(f"  {side:<10} {verdicts[expected]}/{sum(verdicts.values())} {expected}   {dict(verdicts)}")
    write(f"  calls: {run / 'calls.jsonl'}")


@pytest.mark.live
@pytest.mark.parametrize(("record", "side"), CASES)
def test_model_verdict_matches_label(judge, record, side):
    row = judge(record, side)
    assert row["verdict"] == EXPECTED[side], (
        f"{row['category']}: expected {EXPECTED[side]}, got {row['verdict']}: "
        f"{row.get('reason') or row.get('error')}"
    )
