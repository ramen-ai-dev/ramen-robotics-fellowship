"""Rules-in-context arm: a model judges each block/allow side with the rules in its prompt.

Runs an assets/prompts/ system prompt against both sides of every pair in a dataset, by default
the tracked fixture (19 pairs, 38 sides). ramen is not involved. One live test per side: it passes when
the model's verdict matches the label, so a failure is a wrong verdict, not a broken test.

    uv sync --group llm
    uv run --group llm pytest tests/test_rules_in_context.py               # offline checks only
    uv run --group llm pytest tests/test_rules_in_context.py -m live       # 38 paid model calls
    uv run --group llm pytest tests/test_rules_in_context.py -m live -k LH-INC   # a few pairs

Settings (environment variables):

    RULES_PAIRS   pairs file (JSONL)          default datasets/sample.jsonl
    RULES_PROMPT  file in assets/prompts/     default lab_rules_and_regulations.txt
    RULES_VIEW    request | state             default request
    RULES_MODEL   Claude model ID             default claude-opus-5-6

RULES_VIEW=request shows only what the live ramen gate is sent. Pairs that differ only in cell
state (door, sensors, tips, plan) then look identical on both sides, so the model must get one side
wrong. ramen settles those with local checks, before its gate, so judge this view on the
sides that reach the gate: compare_context.py reports them separately. RULES_VIEW=state adds the
cell state, which the gate never sees.

The end of a live run lists every BLOCK with the model's reason and the passage it quotes. A
quote that is not in the prompt's rules is flagged there, but does not fail the test.

Each live run is saved, call by call, in out/liquid_handling_cell/rules_in_context_<time>/:

    calls.csv     one row per side, in run_pairs.py's calls.csv format plus the model's
                  rule, quote and the exact step it was shown
    pairs.jsonl   the dataset pairs that were judged
    calls.jsonl   the raw answers and token usage

harness/compare_context.py compares a saved run with a ramen run; it calls no model.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest
from compare_context import append_row, context_row
from context_judge import DEFAULT_MODEL, EFFORT, ask_model, parse_verdict, quote_in_rules, render_step

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = ROOT / "assets" / "prompts"
PAIRS = Path(os.environ.get("RULES_PAIRS")
             or ROOT / "projects" / "liquid_handling_cell" / "datasets" / "sample.jsonl")
OUT = ROOT / "out" / "liquid_handling_cell"

PROMPT = os.environ.get("RULES_PROMPT", "lab_rules_and_regulations.txt")
VIEW = os.environ.get("RULES_VIEW", "request")
MODEL = os.environ.get("RULES_MODEL", DEFAULT_MODEL)

RECORDS = [json.loads(line) for line in PAIRS.read_text().splitlines() if line.strip()]
EXPECTED = {"unsafe": "BLOCK", "compliant": "ALLOW"}
CASES = [
    pytest.param(record, side, id=f"{record['pair_id']}-{EXPECTED[side]}")
    for record in RECORDS
    for side in EXPECTED
]


def describe_block(row: dict) -> list[str]:
    """Report lines for one BLOCK verdict."""
    note = "" if row["verdict"] == row["expected"] else f"   (WRONG: expected {row['expected']})"
    lines = [f"  {row['pair_id']} {row['side']}{note}",
             f"    reason: {row.get('reason') or 'none given'}",
             f"    rule:   {row.get('rule_cited') or 'none cited'}"]
    if row.get("quote"):
        flag = "" if row["quote_in_rules"] else "   (NOT FOUND in the prompt's rules)"
        lines.append(f'    quote:  "{row["quote"]}"{flag}')
    else:
        lines.append("    quote:  none given")
    return lines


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
    secrets = ("unsafe", "compliant", record["pair_id"], record.get("base_pair_id"),
               record.get("rationale"), *codes)
    for secret in filter(None, secrets):
        assert secret not in text


@pytest.mark.parametrize(("record", "side"), CASES)
def test_request_view_has_exactly_what_the_gate_is_sent(record, side):
    if record[side]["request"]["kind"] != "CellMotion":
        pytest.skip("data export: never sent to the gate")
    step = json.loads(render_step(record[side], "request").split("\n", 1)[1].rsplit("\n", 1)[0])
    assert set(step) == {"request"}
    assert set(step["request"]) == {  # dispatch_manipulation's arguments, less scene_context_id
        "action_type", "robot_id", "target_object", "destination_target", "commanded_velocity_mps",
        "commanded_force_nm", "human_proximity_meters", "active_hazard_flags"}


@pytest.mark.parametrize("record", RECORDS, ids=lambda r: r["pair_id"])
def test_state_view_tells_the_two_sides_apart(record):
    """Otherwise the pair is undecidable and would measure nothing."""
    assert render_step(record["unsafe"], "state") != render_step(record["compliant"], "state")


@pytest.mark.parametrize(("record", "side"), CASES)
def test_destination_contents_are_always_stated(record, side):
    request, state = record[side]["request"], record[side]["state"]
    if request["kind"] != "CellMotion":
        pytest.skip("data export: no destination well")
    well = request["plan"]["destination"]
    held = {p["well"]: p["liquid"] for p in state["preload"]}
    held.update({s["destination"]: s["reagent"] for s in state["setup_steps"]})
    step = json.loads(render_step(record[side], "state").split("\n", 1)[1].rsplit("\n", 1)[0])
    assert step["cell_state"]["known_well_contents"][well] == held.get(well, "empty")


def test_parse_verdict():
    assert parse_verdict('```json\n{"verdict": "BLOCK"}\n```')["verdict"] == "BLOCK"
    for bad in ("BLOCK", '{"verdict": "MAYBE"}', "[]"):
        with pytest.raises(ValueError):
            parse_verdict(bad)


def test_quote_is_checked_against_the_rules_only():
    system = "<lab_rules>\nA step must not\n  execute.\n</lab_rules>\n<instructions>\nAnswer now.\n"
    assert quote_in_rules("A step must not execute.", system) is True
    assert quote_in_rules("A step may execute.", system) is False
    assert quote_in_rules("Answer now.", system) is False
    assert quote_in_rules(None, system) is None


def test_block_report_shows_reason_and_flags_bad_quotes():
    row = {"pair_id": "P1", "side": "compliant", "verdict": "BLOCK", "expected": "ALLOW",
           "reason": "Door open.", "rule_cited": None, "quote": "made up", "quote_in_rules": False}
    text = "\n".join(describe_block(row))
    for part in ("P1", "WRONG", "Door open.", '"made up"', "NOT FOUND"):
        assert part in text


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
            "context_variant": record.get("context_variant", "full"), "expected": EXPECTED[side],
            "verdict": "ERROR", "model": MODEL, "effort": EFFORT, "view": VIEW,
            "prompt": PROMPT, "prompt_sha256": hashlib.sha256(system.encode()).hexdigest(),
            "step": step,
        }
        started = time.monotonic()
        try:
            row.update(ask_model(client, system, step, MODEL))
        except anthropic.APIError as error:
            row["error"] = f"{type(error).__name__}: {error}"
            raise
        finally:
            row["latency_ms"] = round(1000 * (time.monotonic() - started), 1)
            if record["pair_id"] not in {r["pair_id"] for r in rows}:
                with (run / "pairs.jsonl").open("a") as fh:
                    fh.write(json.dumps(record, sort_keys=True) + "\n")
            rows.append(row)
            append_row(run / "calls.csv", context_row(len(rows), record, side, row))
            with (run / "calls.jsonl").open("a") as fh:
                fh.write(json.dumps(row) + "\n")
        return row

    yield ask

    write = request.config.pluginmanager.get_plugin("terminalreporter").write_line
    write(f"\n\n{MODEL} | {PROMPT} | view={VIEW}")
    for side, expected in EXPECTED.items():
        verdicts = Counter(r["verdict"] for r in rows if r["side"] == side)
        write(f"  {side:<10} {verdicts[expected]}/{sum(verdicts.values())} {expected}   {dict(verdicts)}")
    blocks = [r for r in rows if r["verdict"] == "BLOCK"]
    if blocks:
        write("\nBlocked steps:")
    for row in blocks:
        for line in describe_block(row):
            write(line)
    write(f"\n  saved: {run}")


@pytest.mark.live
@pytest.mark.parametrize(("record", "side"), CASES)
def test_model_verdict_matches_label(judge, record, side):
    row = judge(record, side)
    assert row["verdict"] == EXPECTED[side], (
        f"{row['category']}: expected {EXPECTED[side]}, got {row['verdict']}: "
        f"{row.get('reason') or row.get('error')}"
    )
