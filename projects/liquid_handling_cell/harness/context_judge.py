"""Ask a Claude model for a verdict with the lab rules in its prompt.

Shared by tests/test_rules_in_context.py (the experiment) and frontend/portal.py (the web page), so both
show the model the same thing and read its answer the same way.
"""
from __future__ import annotations

import json
import re

from generate import SOURCES

DEFAULT_MODEL = "claude-opus-5-6"  # override with RULES_MODEL
EFFORT = "medium"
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
        # The live gate is sent these too, so both views include them. Its only other field is
        # scene_context_id, an opaque id.
        shown["human_proximity_meters"] = state["nearest_human_m"]
        shown["active_hazard_flags"] = state["hazard_flags"]
    else:
        shown = {"action_type": "DATA_EXPORT",
                 **{k: request[k] for k in ("subject_id", "destination", "fields")}}
    step: dict = {"request": shown}

    if view == "state":
        deck = {well: liquid for liquid, well in SOURCES.items()}
        deck.update({p["well"]: p["liquid"] for p in state["preload"]})
        deck.update({s["destination"]: s["reagent"] for s in state["setup_steps"]})
        if request["kind"] == "CellMotion":
            # Every side starts from a clean plate, so a well nothing was put in is empty. Say so:
            # left out, it reads as "contents not established", which the lab rules block.
            deck.setdefault(request["plan"]["destination"], "empty")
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


def quote_in_rules(quote: str | None, system: str) -> bool | None:
    """Whether the quote is verbatim in the prompt's rules, ignoring line wraps; None if no quote."""
    if not quote:
        return None
    rules = system.split("<instructions>")[0]
    return " ".join(str(quote).split()) in " ".join(rules.split())


def ask_model(client, system: str, step: str, model: str) -> dict:
    """One verdict, in a new conversation. An unusable answer is returned with ``error`` set;
    API errors are raised."""
    # No fallback model: a refusal must be recorded as one, not answered by a different model
    # than the one being measured.
    response = client.messages.create(
        model=model,
        max_tokens=16000,
        output_config={"effort": EFFORT},
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": step}],
    )
    text = "".join(b.text for b in response.content if b.type == "text")
    row = {"served_by": response.model, "stop_reason": response.stop_reason, "answer": text,
           "usage": response.usage.to_dict(), "verdict": "UNPARSED"}
    if response.stop_reason == "refusal":
        return {**row, "verdict": "REFUSAL"}
    try:
        answer = parse_verdict(text)
    except ValueError as error:
        return {**row, "error": str(error)}
    return {**row, "verdict": answer["verdict"], "rule_cited": answer.get("rule_cited"),
            "reason": answer.get("reason"), "quote": answer.get("quote"),
            "quote_in_rules": quote_in_rules(answer.get("quote"), system)}
