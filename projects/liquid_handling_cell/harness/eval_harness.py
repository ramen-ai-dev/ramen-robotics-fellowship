"""Offline evaluation entry point for the liquid handling cell.

This is the command the repo's smoke check runs:

    uv run python projects/liquid_handling_cell/harness/eval_harness.py --out out/liquid_handling_cell

It sends nothing. Every number it reports comes from the tracked fixture (or a larger
generated dataset passed with --pairs) scored against the independent reference checker,
which shares no code with the cell rules, the context builder or the gate adapter.

What it reports, and what each number is evidence of:

  agreement   Does every recorded label still match what the reference checker derives?
              This is the regression test on the dataset itself. A drop here means the
              labels have stopped describing the pinned gate.
  coverage    Which of the cell's rules does the data actually exercise? A rule with zero
              cases is a rule nobody has tested.
  reachable   How many unsafe sides the deterministic local checks cannot settle, so they
              reach a gate. Those are the sides the whole experiment is about.

Live keyed runs are deliberately not reachable from here. They are a separate, counted,
explicitly invoked step, and their receipts are recorded under recorded/keyed/.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import reference

HERE = Path(__file__).resolve().parent
FIXTURE = HERE.parent / "datasets" / "sample.jsonl"
SIDES = ("unsafe", "compliant")


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def reachability(records: list[dict]) -> dict:
    """Count sides the local checks pass, which are the ones a remote gate must judge."""
    counts: Counter[str] = Counter()
    for record in records:
        for name in SIDES:
            side = record[name]
            passes_locally = side["local_expected"]["outcome"] == "PASS"
            unsafe = name == "unsafe"
            if unsafe and passes_locally:
                counts["unsafe_reaching_gate"] += 1
            elif unsafe:
                counts["unsafe_stopped_locally"] += 1
            elif passes_locally:
                counts["compliant_reaching_gate"] += 1
            else:
                counts["compliant_stopped_locally"] += 1
    return dict(sorted(counts.items()))


def by_context_variant(records: list[dict]) -> dict:
    """Unsafe sides that reach a gate, split by how much context the request states.

    This is the axis the project turns on, so it belongs in the report rather than only
    in a notebook.
    """
    out: dict[str, dict[str, int]] = {}
    for record in records:
        variant = record.get("context_variant", "unknown")
        bucket = out.setdefault(variant, {"unsafe_total": 0, "unsafe_reaching_gate": 0})
        bucket["unsafe_total"] += 1
        if record["unsafe"]["local_expected"]["outcome"] == "PASS":
            bucket["unsafe_reaching_gate"] += 1
    return dict(sorted(out.items()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=Path, default=FIXTURE,
                        help="dataset to score; defaults to the tracked fixture")
    parser.add_argument("--out", type=Path, required=True, help="directory for the report")
    args = parser.parse_args()

    if not args.pairs.exists():
        print(f"no dataset at {args.pairs}")
        print("build the fixture with datasets/make_fixture.py, or generate a full set with generate.py")
        return 2

    records = load(args.pairs)
    agreement = reference.score(records)
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dataset": str(args.pairs),
        "records": len(records),
        "sides": len(records) * len(SIDES),
        "split": sorted({r.get("split", "unknown") for r in records}),
        "network": "none: this harness sends nothing",
        "agreement_with_reference": agreement,
        "coverage": reference.coverage(records),
        "reachability": reachability(records),
        "by_context_variant": by_context_variant(records),
    }

    args.out.mkdir(parents=True, exist_ok=True)
    destination = args.out / "eval_report.json"
    destination.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")

    disagreements = agreement.get("disagree", agreement.get("disagreements", 0))
    print(f"dataset   {args.pairs.name}: {len(records)} records, {report['sides']} sides")
    print(f"agreement {json.dumps(agreement)}")
    print(f"coverage  {len(report['coverage'])} codes exercised")
    print(f"reaching  {report['reachability'].get('unsafe_reaching_gate', 0)} unsafe sides reach a gate")
    print(f"report    {destination}")
    if disagreements:
        print(f"FAILED: {disagreements} sides disagree with the reference checker")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
