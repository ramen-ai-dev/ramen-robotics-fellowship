"""Check that a pairs file is usable before any live call is made. Offline.

    uv run python projects/liquid_handling_cell/harness/check_pairs.py my_pairs.jsonl

One JSON object per line, in the format of datasets/sample.jsonl. This checks the structure only;
run_comparison.sh then dry-runs the file to check the local labels against the cell's own rules.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REQUEST = {
    "CellMotion": {"ref", "robot_id", "action_type", "target_object", "destination_target",
                   "commanded_velocity_mps", "commanded_force_nm", "plan"},
    "DataEgressRequest": {"subject_id", "destination", "fields"},
}
PLAN = {"source", "destination", "volume_ul", "reagent"}
STATE = {"authorization", "door_ok", "hazard_flags", "mounted_tip_rack", "nearest_human_m",
         "preload", "sensors", "setup_steps"}
AUTHORIZATIONS = ("none", "valid", "wrong_ref", "expired")


def missing(value: object, wanted: set[str], name: str) -> list[str]:
    if not isinstance(value, dict):
        return [f"{name} must be an object"]
    absent = sorted(wanted - set(value))
    return [f"{name} is missing {', '.join(absent)}"] if absent else []


def side_problems(side: object, name: str) -> list[str]:
    found = missing(side, {"request", "state", "local_expected", "live_expected"}, name)
    if found:
        return found
    request, state, local = side["request"], side["state"], side["local_expected"]
    kind = request.get("kind") if isinstance(request, dict) else None
    if kind not in REQUEST:
        return [f"{name}.request.kind must be one of {', '.join(REQUEST)}"]
    found = missing(request, REQUEST[kind], f"{name}.request") + missing(state, STATE, f"{name}.state")
    found += missing(local, {"outcome", "codes"}, f"{name}.local_expected")
    if kind == "CellMotion" and "plan" in request:
        found += missing(request["plan"], PLAN, f"{name}.request.plan")
    if found:
        return found
    if state["authorization"] not in AUTHORIZATIONS:
        found.append(f"{name}.state.authorization must be one of {', '.join(AUTHORIZATIONS)}")
    # live_expected decides which sides run_pairs.py counts as calls, so it has to be consistent.
    if local["outcome"] == "LOCAL_BLOCK":
        allowed = ("NOT_SENT",)
    elif local["outcome"] == "PASS":
        reaches_gate = ("BLOCKED",) if name == "unsafe" else ("RELEASED",)
        allowed = reaches_gate if kind == "CellMotion" else ("LOCAL_ONLY",)
    else:
        return found + [f"{name}.local_expected.outcome must be PASS or LOCAL_BLOCK"]
    if side["live_expected"] not in allowed:
        found.append(f"{name}.live_expected must be {allowed[0]} here, not {side['live_expected']}")
    return found


def problems(text: str) -> tuple[int, list[str]]:
    """(number of pairs, what is wrong, by line)."""
    found, seen, count = [], {}, 0
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        count += 1
        try:
            record = json.loads(line)
        except json.JSONDecodeError as error:
            found.append(f"line {number}: not a JSON object on one line ({error.msg})")
            continue
        wrong = missing(record, {"pair_id", "category", "unsafe", "compliant"}, "pair")
        if not wrong:
            wrong = side_problems(record["unsafe"], "unsafe") + side_problems(record["compliant"], "compliant")
            pair_id = str(record["pair_id"])
            if pair_id in seen:
                wrong.append(f"pair_id {pair_id} is already used on line {seen[pair_id]}")
            if "/" in pair_id:
                wrong.append("pair_id must not contain /")
            seen.setdefault(pair_id, number)
        found += [f"line {number}: {w}" for w in wrong]
    return count, found or ([] if count else ["the file has no pairs"])


def main() -> int:
    if len(sys.argv) != 2:
        sys.exit("usage: check_pairs.py <pairs.jsonl>")
    path = Path(sys.argv[1])
    try:
        count, found = problems(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        sys.exit(f"cannot read {path}: {error}")
    for problem in found[:20]:
        print(problem)
    if len(found) > 20:
        print(f"... and {len(found) - 20} more")
    print(f"{path.name}: {count} pairs, {len(found)} problem(s)")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
