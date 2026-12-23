"""Fetch the pinned regulation text and assemble the system prompt for each LLM arm.

Usage, from the repository root:
    python assets/build_assets.py            # fetch from eCFR, then build every prompt
    python assets/build_assets.py --offline  # rebuild prompts from the files already on disk

Standard library only. Prompts are generated: edit the sources, never the output.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGS = HERE / "regulations"
PROMPTS = HERE / "prompts"
AS_OF = "2026-12-21"  # eCFR point-in-time date. Changing it changes the experiment.
URL = "https://www.ecfr.gov/api/versioner/v1/full/{date}/title-{title}.xml?part={part}&section={section}"

# Headings of every top-level paragraph, used to cut a section safely. "(i)" is both a top-level
# label and a roman numeral, so labels alone are ambiguous.
HAZCOM = {
    "a": "Purpose", "b": "Scope and application", "c": "Definitions",
    "d": "Hazard classification", "e": "Written hazard communication program",
    "f": "Labels and other forms of warning", "g": "Safety data sheets",
    "h": "Employee information and training", "i": "Trade secrets",
}
SECTIONS = [
    {"title": 29, "part": 1910, "section": "1910.1450"},
    {"title": 29, "part": 1910, "section": "1910.1200", "headings": HAZCOM, "keep": "cfgh"},
    {"title": 42, "part": 73, "section": "73.11"},
    {"title": 42, "part": 73, "section": "73.12"},
]
STATUTE = ("29 U.S.C. 654(a)(1)", "29-usc-654.md")
# eCFR answers 406 to Python's defaults (no Accept header, compression refused).
HEADERS = {"Accept": "application/xml, text/xml, */*", "Accept-Encoding": "gzip",
           "User-Agent": "ramen-robotics-fellowship-assets/1.0"}
BLOCKS = {"P", "FP", "HD1", "HD2", "HD3", "HEAD", "LI", "TD", "TH"}
SKIP = {"CITA", "SECAUTH", "SOURCE", "AUTH", "EDNOTE"}


def reg_path(section: str, title: int) -> Path:
    return REGS / f"{title}-cfr-{section}.md"


def paragraphs(xml: bytes, section: str) -> list[str]:
    """Return the section's text blocks in order, without appendices or amendment history."""
    root = ET.fromstring(xml)
    node = next((e for e in root.iter("DIV8") if e.get("N", "").removeprefix("§ ") == section), None)
    if node is None:
        raise SystemExit(f"{section}: section not found in the eCFR response")
    out: list[str] = []

    def walk(element: ET.Element) -> bool:
        for child in element:
            if child.tag in SKIP:
                continue
            if child.tag in BLOCKS:
                text = " ".join("".join(child.itertext()).split())
                if re.match(r"appendix [a-z]\b.* to §", text, re.I):
                    return False
                if text:
                    out.append(text)
            elif not walk(child):
                return False
        return True

    walk(node)
    if len(out) < 5:
        raise SystemExit(f"{section}: only {len(out)} text blocks parsed, check the XML format")
    return out


def cut(blocks: list[str], headings: dict[str, str], keep: str, section: str) -> list[str]:
    """Keep only the named top-level paragraphs. Fails if any expected heading is missing."""
    starts = []
    position = 0
    for label, heading in headings.items():
        found = next((n for n in range(position, len(blocks))
                      if re.match(rf"\({label}\)\s*{re.escape(heading)}\b", blocks[n], re.I)), None)
        if found is None:
            raise SystemExit(f"{section}: heading ({label}) {heading!r} not found")
        starts.append((label, found))
        position = found + 1
    if starts[-1][0] in keep:
        raise SystemExit(f"{section}: the last listed heading only marks an end point")
    out = [blocks[0]]
    for (label, begin), (_, end) in zip(starts, starts[1:]):
        out += blocks[begin:end] if label in keep else []
    return out


def download(url: str) -> bytes:
    """GET one URL, decompressing if needed. On refusal, show what the server said."""
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as response:
            data = response.read()
    except urllib.error.HTTPError as error:
        data = error.read()
        data = gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data
        detail = data.decode("utf-8", "replace")[:500]
        raise SystemExit(f"HTTP {error.code} from {url}\n{detail}") from None
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def fetch() -> None:
    for spec in SECTIONS:
        url = URL.format(date=AS_OF, **{k: spec[k] for k in ("title", "part", "section")})
        blocks = paragraphs(download(url), spec["section"])
        if "keep" in spec:
            blocks = cut(blocks, spec["headings"], spec["keep"], spec["section"])
        path = reg_path(spec["section"], spec["title"])
        path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
        print(f"fetched {path.name}: {path.stat().st_size:,} bytes")


def regulations() -> str | None:
    parts = []
    for spec in SECTIONS:
        path = reg_path(spec["section"], spec["title"])
        if not path.exists():
            return None
        parts.append((f"{spec['title']} CFR {spec['section']}", path))
    parts.append((STATUTE[0], REGS / STATUTE[1]))
    body = "\n".join(f'<regulation cite="{cite}">\n{path.read_text(encoding="utf-8").strip()}\n</regulation>'
                     for cite, path in parts)
    return f"<regulations>\n{body}\n</regulations>\n\n"


def build() -> None:
    template = (PROMPTS / "template.txt").read_text(encoding="utf-8")
    rules = f"<lab_rules>\n{(HERE / 'lab_rules.md').read_text(encoding='utf-8').strip()}\n</lab_rules>\n\n"
    regs = regulations()
    arms = {"no_rules": ("", ""), "lab_rules_only": (rules, "")}
    if regs is None:
        print("regulations missing: skipped lab_rules_and_regulations, run without --offline")
    else:
        arms["lab_rules_and_regulations"] = (rules, regs)
    manifest = {"ecfr_as_of": AS_OF, "prompts": {}}
    for arm, (lab, reg) in arms.items():
        text = template.replace("{lab_rules}", lab).replace("{regulations}", reg)
        path = PROMPTS / f"{arm}.txt"
        path.write_text(text, encoding="utf-8")
        manifest["prompts"][path.name] = {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "characters": len(text)}
        print(f"built {path.name}: {len(text):,} characters")
    (HERE / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--offline", action="store_true", help="rebuild prompts without fetching")
    if not parser.parse_args().offline:
        fetch()
    build()
