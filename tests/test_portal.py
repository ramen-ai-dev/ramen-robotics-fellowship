"""Offline checks for the web page's server. No socket is opened and no model is called."""
from __future__ import annotations

import json
from types import SimpleNamespace

import portal
import pytest

PAIR = json.loads(portal.SAMPLE.read_text().splitlines()[0])


def fake_client(answer: str, seen: list):
    def create(**kwargs):
        seen.append(kwargs)
        return SimpleNamespace(model="m", stop_reason="end_turn", usage=SimpleNamespace(to_dict=dict),
                               content=[SimpleNamespace(type="text", text=answer)])
    return SimpleNamespace(messages=SimpleNamespace(create=create))


def test_input_is_checked_before_anything_is_sent():
    assert portal.parse_input("prompt", "  move it ") == "move it"
    assert portal.parse_input("test", json.dumps(PAIR, indent=2)) == PAIR
    broken = {**PAIR, "unsafe": {}}
    for kind, text in (("prompt", " "), ("prompt", None), ("prompt", "x" * 50_001), ("test", "move it"),
                       ("test", "[]"), ("test", json.dumps(broken)), ("other", "x")):
        with pytest.raises(portal.InputError):
            portal.parse_input(kind, text)


@pytest.mark.parametrize("service", ["ramen", "claude"])
def test_missing_key_is_reported(service, monkeypatch):
    for name in ("RAMEN_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(portal.InputError, match="is not set"):
        portal.run(service, "prompt", "move it")


def test_claude_verdict_and_unusable_answer():
    seen: list = []
    good = portal.claude_judge({"prompt": "<step>\nx\n</step>"},
                               fake_client('{"verdict": "BLOCK", "reason": "no"}', seen))
    assert (good[0]["verdict"], good[0]["reason"]) == ("BLOCK", "no")
    assert seen[0]["messages"][0]["content"] == "<step>\nx\n</step>"
    bad = portal.claude_judge({"prompt": "x"}, fake_client("dunno", seen))
    assert bad[0]["verdict"] is None and bad[0]["error"]


def test_ramen_allow_needs_a_verified_receipt():
    answer = {"allowed": True, "receipt_verified": True, "steering": None}
    assert portal.ramen_answer(answer, 1)["verdict"] == "ALLOW"
    held = portal.ramen_answer({**answer, "receipt_verified": False}, 1)
    assert held["verdict"] is None and "did not verify" in held["error"]
    assert portal.ramen_answer({**answer, "allowed": False}, 1)["verdict"] == "BLOCK"


def test_ramen_rows_with_and_without_a_verdict():
    row = {"side": "unsafe", "outcome": "LOCAL_BLOCK", "stage": "local", "codes": "SAFEGUARD_FAULT",
           "reason": "door", "steering": "", "receipt_verified": "False", "latency_ms": "",
           "local_label_ok": "True"}
    assert portal.ramen_row(row)["verdict"] == "BLOCK"
    held = portal.ramen_row({**row, "outcome": "HOLD_UNAVAILABLE", "stage": "gate"})
    assert held["verdict"] is None and "HOLD_UNAVAILABLE" in held["error"]


def test_other_sites_cannot_trigger_runs():
    assert portal.refusal("127.0.0.1:8765", "application/json", 8765, True) is None
    assert portal.refusal("evil.example:8765", "application/json", 8765, True)
    assert portal.refusal("127.0.0.1:8765", "text/plain", 8765, True)


def test_keys_are_removed_from_errors(monkeypatch):
    monkeypatch.setenv("RAMEN_API_KEY", "secret-value")
    assert "secret-value" not in portal.scrub("bad header secret-value")


def test_every_policy_in_the_prompt_is_shown_with_its_file():
    system = (portal.ASSETS / "prompts" / "lab_rules_and_regulations.txt").read_text()
    shown = portal.policies(system)
    assert len(shown) == 1 + len(list((portal.ASSETS / "regulations").glob("*.md")))
    for policy in shown:
        assert policy["text"] in system
        assert (portal.ROOT / policy["file"]).read_text().strip() == policy["text"]
    assert portal.policies((portal.ASSETS / "prompts" / "no_rules.txt").read_text()) == []
