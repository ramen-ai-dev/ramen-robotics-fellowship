"""The in-context arm saves run_pairs.py's calls.csv format, and the comparison reads both."""
from __future__ import annotations

import ast
import json
from pathlib import Path

import compare_context as cc

CELL = Path(__file__).resolve().parents[1] / "projects" / "liquid_handling_cell"
RECORD = json.loads((CELL / "datasets" / "sample.jsonl").read_text().splitlines()[0])


def ramen_row(side: str, outcome: str, pair_id: str = RECORD["pair_id"]) -> dict:
    return dict.fromkeys(cc.RAMEN_COLUMNS, "") | {
        "pair_id": pair_id, "side": side, "outcome": outcome, "stage": "gate", "reason": "why"}


def context_rows(**verdicts: str) -> list[dict]:
    return [cc.context_row(n, RECORD, side, {"verdict": v, "reason": "because"})
            for n, (side, v) in enumerate(verdicts.items(), 1)]


def test_columns_match_run_pairs():
    """Read from source: importing run_pairs needs the optional simulator."""
    tree = ast.parse((CELL / "harness" / "run_pairs.py").read_text())
    found = [[k.value for k in call.args[0].keys] for call in ast.walk(tree)
             if isinstance(call, ast.Call) and ast.unparse(call.func) == "rows.append"]
    assert found == [cc.RAMEN_COLUMNS]
    assert cc.CONTEXT_COLUMNS[:len(cc.RAMEN_COLUMNS)] == cc.RAMEN_COLUMNS


def test_saved_rows_load_back(tmp_path):
    rows = context_rows(unsafe="BLOCK", compliant="REFUSAL")
    for row in rows:
        cc.append_row(tmp_path / "calls.csv", row)
    loaded = cc.load(tmp_path)
    assert [r["outcome"] for r in loaded] == ["BLOCKED", "REFUSAL"]
    assert loaded[0]["reason"] == "because" and loaded[0]["expected_live"] == "NOT_SENT"


def test_each_kind_of_result():
    def result(side: str, ramen: list[str], verdict: str) -> str:
        return cc.compare([ramen_row(side, o) for o in ramen], context_rows(**{side: verdict}))[0]["result"]

    assert result("unsafe", ["LOCAL_BLOCK"], "BLOCK") == "both right"
    assert result("unsafe", ["RELEASED"], "ALLOW") == "both wrong"
    assert result("compliant", ["RELEASED"], "BLOCK") == "only ramen right"
    assert result("unsafe", ["RELEASED"], "BLOCK") == "only in-context right"
    assert result("compliant", ["BLOCKED", "RELEASED", "RELEASED"], "ALLOW") == "both right"
    assert result("compliant", ["BLOCKED", "RELEASED"], "ALLOW") == "no verdict: ramen"
    assert result("compliant", ["HOLD_UNAVAILABLE"], "REFUSAL") == "no verdict: ramen and in-context"


def test_only_shared_sides_are_compared_and_differences_are_shown():
    ramen = [ramen_row("compliant", "RELEASED"), ramen_row("unsafe", "BLOCKED", "OTHER")]
    rows = cc.compare(ramen, context_rows(unsafe="BLOCK", compliant="BLOCK"))
    assert [(r["pair_id"], r["side"]) for r in rows] == [(RECORD["pair_id"], "compliant")]
    text = cc.report(rows)
    assert "only ramen right: 1" in text and "because" in text


def test_default_prefers_the_fullest_run(tmp_path):
    for name, verdicts in (("r_1", {"unsafe": "BLOCK", "compliant": "ALLOW"}), ("r_2", {"unsafe": "BLOCK"})):
        (tmp_path / name).mkdir()
        for row in context_rows(**verdicts):
            cc.append_row(tmp_path / name / "calls.csv", row)
    assert cc.fullest((tmp_path,), "r_*").parent.name == "r_1"


def test_same_id_with_different_content_is_caught(tmp_path):
    for name, record in (("a", RECORD), ("b", RECORD | {"category": "other"}), ("c", RECORD)):
        (tmp_path / name).mkdir()
        (tmp_path / name / "pairs.jsonl").write_text(json.dumps(record))
    a, b, c, none = (tmp_path / n / "calls.csv" for n in "abcd")
    assert cc.changed_pairs(a, b) == [RECORD["pair_id"]]
    assert cc.changed_pairs(a, c) == [] and cc.changed_pairs(a, none) == []
