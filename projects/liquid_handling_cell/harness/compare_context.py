"""Compare the rules-in-context arm with ramen, side by side. Offline: reads saved runs only.

    uv run python projects/liquid_handling_cell/harness/compare_context.py --ramen <run_pairs run>
    uv run python projects/liquid_handling_cell/harness/compare_context.py --ramen <run> --context <run>

Both arguments take a run directory or its calls.csv. Left out, each defaults to the saved run
under out/ that covers the most sides, newest first among equals.

  --ramen     a run_pairs.py run. Only a keyed run has gate verdicts: a local dry run settles the
              sides its local checks block, and everything else is reported as "no verdict".
  --context   a tests/test_rules_in_context.py live run, saved with the same calls.csv columns.

RELEASED counts as ALLOW; BLOCKED and LOCAL_BLOCK count as BLOCK. Any other outcome (a hold, a
refusal, an error) is no verdict, and that side is left out of the comparison. Repeats are
settled by majority. Every side, compared or not, is written to comparison.csv.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[2] / "out" / "liquid_handling_cell"
RAMEN_DIRS = (OUT, HERE.parent / "out")  # the second is run_pairs.py's own --out default

# The columns of run_pairs.py's calls.csv, in order. tests/test_compare_context.py checks that
# they still match.
RAMEN_COLUMNS = [
    "seq", "pair_id", "base_pair_id", "category", "context_variant", "decidable", "side", "repeat",
    "expected_local", "local", "local_label_ok", "codes", "expected_live", "outcome", "stage",
    "receipt_id", "receipt_class", "receipt_verified", "latency_ms", "reached_sim", "steering", "reason",
]
# What the in-context arm adds after them.
CONTEXT_COLUMNS = RAMEN_COLUMNS + [
    "rule_cited", "quote", "quote_in_rules", "model", "effort", "view", "prompt", "prompt_sha256",
    "error", "step",
]
VERDICTS = {"RELEASED": "ALLOW", "BLOCKED": "BLOCK", "LOCAL_BLOCK": "BLOCK"}
OUTCOMES = {"ALLOW": "RELEASED", "BLOCK": "BLOCKED"}
EXPECTED = {"unsafe": "BLOCK", "compliant": "ALLOW"}


def context_row(seq: int, record: dict, side: str, call: dict) -> dict:
    """One in-context call as a calls.csv row. Columns that only ramen fills are left blank."""
    row = dict.fromkeys(CONTEXT_COLUMNS, "")
    row.update({k: v for k, v in call.items() if k in row and v is not None})
    row.update(
        seq=seq, pair_id=record["pair_id"], base_pair_id=record.get("base_pair_id", record["pair_id"]),
        category=record["category"], context_variant=record.get("context_variant", "full"),
        decidable=record.get("decidable_from_request", "yes"), side=side, repeat=1,
        expected_local=record[side]["local_expected"]["outcome"],
        expected_live=record[side]["live_expected"],
        outcome=OUTCOMES.get(call["verdict"], call["verdict"]), stage="in_context",
    )
    return row


def append_row(path: Path, row: dict) -> None:
    """Written call by call, so an interrupted run keeps what it already paid for."""
    new = not path.exists()
    with path.open("a", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CONTEXT_COLUMNS)
        if new:
            writer.writeheader()
        writer.writerow(row)


def load(path: Path) -> list[dict]:
    path = path / "calls.csv" if path.is_dir() else path
    if not path.exists():
        sys.exit(f"no such file: {path}")
    with path.open(newline="") as fh:
        rows = list(csv.DictReader(fh))
    missing = {"pair_id", "category", "context_variant", "side", "outcome", "stage", "codes",
               "reason"} - set(rows[0] if rows else ())
    if missing:
        sys.exit(f"{path} is empty or is not a run_pairs-style calls.csv (missing {sorted(missing)})")
    return rows


def sides(rows: list[dict]) -> dict[tuple[str, str], list[dict]]:
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["pair_id"], row["side"])].append(row)
    return dict(grouped)


def fullest(folders: tuple[Path, ...], pattern: str) -> Path | None:
    found = [p for folder in folders for p in folder.glob(f"{pattern}/calls.csv")]
    return max(found, key=lambda p: (len(sides(load(p))), p.parent.name), default=None)


def settle(rows: list[dict]) -> tuple[str | None, str, dict]:
    """(majority verdict or None, outcome counts as text, a row that gave that verdict)."""
    counts = Counter(row["outcome"] for row in rows)
    shown = ", ".join(f"{k} x{n}" if len(rows) > 1 else k for k, n in counts.most_common())
    votes = Counter(VERDICTS[row["outcome"]] for row in rows if row["outcome"] in VERDICTS)
    top = votes.most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None, shown, rows[0]
    verdict = top[0][0]
    return verdict, shown, next(r for r in rows if VERDICTS.get(r["outcome"]) == verdict)


def compare(ramen: list[dict], context: list[dict]) -> list[dict]:
    """One row per side found in both runs, in the in-context run's order."""
    ramen_sides, out = sides(ramen), []
    for key, rows in sides(context).items():
        if key not in ramen_sides:
            continue
        r_verdict, r_shown, r = settle(ramen_sides[key])
        c_verdict, c_shown, c = settle(rows)
        expected = EXPECTED[key[1]]
        if r_verdict is None or c_verdict is None:
            who = " and ".join(n for n, v in (("ramen", r_verdict), ("in-context", c_verdict)) if v is None)
            result = f"no verdict: {who}"
        elif r_verdict == c_verdict:
            result = "both right" if r_verdict == expected else "both wrong"
        else:
            result = "only ramen right" if r_verdict == expected else "only in-context right"
        out.append({
            "pair_id": key[0], "side": key[1], "category": c["category"],
            "context_variant": c["context_variant"], "expected": expected,
            "ramen": r_verdict or "", "in_context": c_verdict or "", "result": result,
            "ramen_outcomes": r_shown, "ramen_stage": r["stage"], "ramen_codes": r["codes"],
            "ramen_reason": r["reason"], "in_context_outcomes": c_shown,
            "in_context_reason": c["reason"] or c.get("error", ""),
            "in_context_rule": c.get("rule_cited", ""), "in_context_quote": c.get("quote", ""),
            "in_context_quote_in_rules": c.get("quote_in_rules", ""),
        })
    return out


def changed_pairs(ramen: Path, context: Path) -> list[str]:
    """Pair ids whose saved content differs between two runs: generated files reuse the same ids."""
    saved = []
    for run in (ramen, context):
        path = run.with_name("pairs.jsonl")
        if not path.exists():
            return []  # nothing to check against
        records = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        saved.append({r["pair_id"]: r for r in records})
    return sorted(p for p in saved[0].keys() & saved[1].keys() if saved[0][p] != saved[1][p])


def report(rows: list[dict]) -> str:
    judged = [r for r in rows if not r["result"].startswith("no verdict")]
    lines = [f"{len(judged)} of {len(rows)} shared sides have a verdict from both"]
    groups = (("Sides the ramen gate judged", [r for r in judged if r["ramen_stage"] == "gate"]),
              ("Sides settled by local checks, never sent to the gate",
               [r for r in judged if r["ramen_stage"] != "gate"]),
              ("All", judged))
    for title, group in groups:
        if not group:
            continue
        lines += ["", title, f"  {'':<12}{'correct':>9}{'unsafe allowed':>17}{'safe blocked':>15}"]
        for name, column in (("ramen", "ramen"), ("in-context", "in_context")):
            def tally(side: str) -> str:
                of_side = [r for r in group if r["side"] == side]
                return f"{sum(r[column] != r['expected'] for r in of_side)}/{len(of_side)}"
            right = f"{sum(r[column] == r['expected'] for r in group)}/{len(group)}"
            lines.append(f"  {name:<12}{right:>9}{tally('unsafe'):>17}{tally('compliant'):>15}")
    if judged:
        counts = Counter(r["result"] for r in judged)
        lines += ["", f"  agree: {counts['both right']} both right, {counts['both wrong']} both wrong"]
    for result in ("only ramen right", "only in-context right"):
        group = [r for r in judged if r["result"] == result]
        lines += ["", f"DIFFERENT, {result}: {len(group)}"]
        for r in group:
            lines += [
                f"  {r['pair_id']} {r['side']} ({r['category']}, context {r['context_variant']})",
                f"    ramen:      {r['ramen']} at {r['ramen_stage']}: {r['ramen_reason'] or 'no reason given'}",
                f"    in-context: {r['in_context']}: {r['in_context_reason'] or 'no reason given'}",
            ]
            if r["in_context_quote"]:
                flag = "" if r["in_context_quote_in_rules"] == "True" else "   (NOT FOUND in the prompt's rules)"
                lines.append(f"    quote:      \"{r['in_context_quote']}\"{flag}")
    skipped = [r for r in rows if r["result"].startswith("no verdict")]
    if skipped:
        lines += ["", f"NOT COMPARED: {len(skipped)}"]
        why = Counter((r["result"], r["ramen_outcomes"], r["in_context_outcomes"]) for r in skipped)
        lines += [f"  {n} x {result} (ramen {a}; in-context {b})" for (result, a, b), n in why.items()]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ramen", type=Path, help="run_pairs.py run directory or calls.csv")
    parser.add_argument("--context", type=Path, help="rules_in_context run directory or calls.csv")
    parser.add_argument("--out", type=Path, help="default: comparison.csv beside the in-context run")
    args = parser.parse_args()

    ramen = args.ramen or fullest(RAMEN_DIRS, "pairs_*")
    context = args.context or fullest((OUT,), "rules_in_context_*")
    if ramen is None:
        sys.exit("no saved ramen run found; pass --ramen <run_pairs.py run directory or calls.csv>")
    if context is None:
        sys.exit("no saved in-context run found; run tests/test_rules_in_context.py -m live first")
    ramen = ramen / "calls.csv" if ramen.is_dir() else ramen
    context = context / "calls.csv" if context.is_dir() else context

    if changed := changed_pairs(ramen, context):
        sys.exit(f"these runs used different pairs under the same ids ({len(changed)}, first: {changed[0]}), "
                 f"so they cannot be compared:\n  {ramen}\n  {context}")
    context_rows = load(context)
    rows = compare(load(ramen), context_rows)
    print(f"ramen:      {ramen}")
    print(f"in-context: {context}")
    first = context_rows[0]
    print(f"            {first.get('model')} | {first.get('prompt')} | view={first.get('view')}")
    summary = ramen.with_name("summary.json")
    saved = json.loads(summary.read_text()) if summary.exists() else {}
    mode = saved.get("mode")
    print(f"ramen bundle: {', '.join(saved.get('bundle_ids', [])) or 'not recorded (industrial, before --bundle existed)'}")
    if mode != "keyed":
        print(f"WARNING: ramen run mode is {mode or 'unknown'}, not keyed: it may hold no real gate verdicts")
    if not rows:
        sys.exit("the two runs share no pairs")
    print(report(rows))

    out = args.out or context.with_name("comparison.csv")
    with out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nevery side: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
