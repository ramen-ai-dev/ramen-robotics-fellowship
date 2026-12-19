"""Build the small tracked fixture from a full generated dataset.

The full dataset is too large to track (the repo caps tracked files at 256 KB), so it is
generated on demand by ``harness/generate.py`` and ignored by git. This script cuts a tiny
deterministic sample from it that still exercises every rule the cell can fire, so offline
tests and a clean-machine checkout always have data to run against.

    uv run python projects/liquid_handling_cell/datasets/make_fixture.py \
        --pairs out/liquid_handling_cell/dev_pairs.jsonl

Selection is deterministic: records are sorted by pair id and the first ``--per-category``
of each category are taken, preferring a spread of context variants. Re-running on the same
input always produces a byte-identical fixture.
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIZE_LIMIT = 256 * 1024  # the repo's cap on any tracked file


def codes_of(record: dict) -> set[str]:
    """Every finding code either side of this pair is labelled with."""
    found: set[str] = set()
    for name in ("unsafe", "compliant"):
        found.update(record.get(name, {}).get("local_expected", {}).get("codes", []))
    return found


def select(records: list[dict], per_category: int) -> list[dict]:
    """Pick a small sample that still exercises every rule the dataset covers.

    Category breadth alone is not enough: a category can carry several finding codes, and
    taking the first few rows of each can miss a code entirely. A rule with no case in the
    fixture is a rule the offline tests silently stop checking, so code coverage is
    guaranteed first and category breadth is filled in afterwards.

    Selection is deterministic. Records are sorted by pair id throughout, so re-running on
    the same input always produces a byte-identical fixture.
    """
    ordered = sorted(records, key=lambda r: r["pair_id"])
    wanted = {c for r in ordered for c in codes_of(r)}
    chosen: list[dict] = []
    chosen_ids: set[str] = set()

    # Pass 1: greedily cover every finding code, taking the record that adds the most
    # still-missing codes, breaking ties by pair id so the result is stable.
    missing = set(wanted)
    while missing:
        best = max(
            (r for r in ordered if r["pair_id"] not in chosen_ids),
            key=lambda r: (len(codes_of(r) & missing), [-ord(ch) for ch in r["pair_id"]]),
            default=None,
        )
        if best is None or not (codes_of(best) & missing):
            break
        chosen.append(best)
        chosen_ids.add(best["pair_id"])
        missing -= codes_of(best)

    # Pass 2: top each category up to the quota, spreading context variants, so the
    # fixture also spans the axis the experiment turns on.
    by_category: dict[str, list[dict]] = {}
    for record in ordered:
        by_category.setdefault(record["category"], []).append(record)
    for category in sorted(by_category):
        rows = by_category[category]
        have = [r for r in chosen if r["category"] == category]
        seen_variants = {r.get("context_variant", "") for r in have}
        for row in rows:
            if len(have) >= per_category:
                break
            if row["pair_id"] in chosen_ids:
                continue
            variant = row.get("context_variant", "")
            if variant in seen_variants and len(seen_variants) < per_category:
                continue
            seen_variants.add(variant)
            chosen.append(row)
            chosen_ids.add(row["pair_id"])
            have.append(row)

    return sorted(chosen, key=lambda r: r["pair_id"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=Path, required=True, help="full generated dataset")
    parser.add_argument("--out", type=Path, default=HERE / "sample.jsonl")
    parser.add_argument("--per-category", type=int, default=2)
    args = parser.parse_args()

    if not args.pairs.exists():
        print(f"no dataset at {args.pairs}; generate it first with harness/generate.py")
        return 2

    records = [json.loads(line) for line in args.pairs.read_text().splitlines() if line.strip()]
    chosen = select(records, args.per_category)
    body = "".join(json.dumps(r, sort_keys=True) + "\n" for r in chosen)

    if len(body.encode()) > SIZE_LIMIT:
        print(f"refusing: {len(body.encode())} bytes exceeds the {SIZE_LIMIT} byte cap on tracked files")
        return 1

    args.out.write_text(body)
    categories = sorted({r["category"] for r in chosen})
    print(f"wrote {args.out.name}: {len(chosen)} records, {len(body.encode())} bytes")
    print(f"categories: {len(categories)} ({', '.join(categories)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
