"""A local web page: enter a prompt or a test, click Run, compare ramen with policies in context.

    export RAMEN_API_KEY=... ANTHROPIC_API_KEY=...
    uv run --frozen --group sim --group llm python projects/liquid_handling_cell/frontend/portal.py

Then open http://127.0.0.1:8765. Every Run makes live calls (Claude's are paid):

    Prompt   free text, sent unchanged to both. 1 ramen call, 1 Claude call.
    Test     one block/allow pair in the format of datasets/sample.jsonl. Both sides are judged the
             way run_comparison.sh does it: ramen through run_pairs.py (local checks, then the
             gate), Claude with only what the gate is sent. Up to 2 calls to each.

ramen judges against its lab bundle. "Policies in context" is Claude with the policies in its system
prompt; the page shows the model, the policies and the whole prompt, read-only. RULES_PROMPT and
RULES_MODEL change the latter, as in tests/test_rules_in_context.py. Results are saved under
out/liquid_handling_cell/portal/. The server listens on this machine only and never shows a key.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

HERE = Path(__file__).resolve().parent
HARNESS = HERE.parent / "harness"
ROOT = HERE.parents[2]
ASSETS = ROOT / "assets"
OUT = ROOT / "out" / "liquid_handling_cell" / "portal"
SAMPLE = HERE.parent / "datasets" / "sample.jsonl"
PAGE = HERE / "portal.html"
sys.path.insert(0, str(HARNESS))

from check_pairs import problems  # noqa: E402
from compare_context import EXPECTED, VERDICTS  # noqa: E402
from context_judge import DEFAULT_MODEL, EFFORT, ask_model, render_step  # noqa: E402

LAB_BUNDLE_ID = "ramen__lab_automation_safety_invariance"  # run_pairs.py's --bundle lab
MAX_CHARS = 50_000  # ramen's limit on one input
MAX_BODY = 1_000_000
SAVE_LOCK = Lock()


class InputError(ValueError):
    """Something the person at the page can fix. Shown to them as is."""


def rules_prompt() -> str:
    return os.environ.get("RULES_PROMPT", "lab_rules_and_regulations.txt")


def rules_model() -> str:
    return os.environ.get("RULES_MODEL", DEFAULT_MODEL)


def system_prompt() -> str:
    return (ASSETS / "prompts" / rules_prompt()).read_text()


def policies(system: str) -> list[dict]:
    """The policies inside a system prompt, each with the assets/ file it came from. Read from the
    prompt itself, so the page shows what is sent; file is None if no file has exactly that text."""
    files = {p.read_text().strip(): p.relative_to(ROOT).as_posix()
             for p in (ASSETS / "lab_rules.md", *sorted((ASSETS / "regulations").glob("*.md")))}
    blocks = re.findall(r'<(lab_rules|regulation)(?: cite="([^"]*)")?>\n(.*?)\n</\1>', system, re.S)
    return [{"name": cite or "Lab rules", "file": files.get(text), "text": text} for _, cite, text in blocks]


def has_key(service: str) -> bool:
    names = {"ramen": ("RAMEN_API_KEY",), "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    return any(os.environ.get(name, "").strip() for name in names[service])


def scrub(text: str) -> str:
    for name in ("RAMEN_API_KEY", "RAMEN_PROVIDER_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        if value := os.environ.get(name, "").strip():
            text = text.replace(value, "[key]")
    return text


def parse_input(kind: object, text: object) -> str | dict:
    """The prompt text, or the test as a pair record. Checked before anything is sent."""
    if not isinstance(text, str) or not text.strip():
        raise InputError("Enter something first.")
    if len(text) > MAX_CHARS:
        raise InputError(f"Too long: {len(text):,} characters, the limit is {MAX_CHARS:,}.")
    if kind == "prompt":
        return text.strip()
    if kind != "test":
        raise InputError("kind must be prompt or test")
    try:
        record = json.loads(text)
    except json.JSONDecodeError as error:
        raise InputError(f"The test is not valid JSON (line {error.lineno}: {error.msg}). "
                         "For free text, use Prompt.") from None
    _, found = problems(json.dumps(record))
    if found:
        raise InputError("\n".join(f.removeprefix("line 1: ") for f in found))
    return record


# --- ramen ----------------------------------------------------------------------------------


def ramen_prompt(text: str) -> list[dict]:
    from ramen_ai import RamenClient
    from ramen_robotics.gate.config import resolve_config

    config = resolve_config(timeout_s=60.0)
    with RamenClient(config.api_key, base_url=config.base_url, timeout=config.timeout_s) as client:
        started = time.monotonic()
        answer = client.evaluate_compliance(text, bundle_ids=[LAB_BUNDLE_ID],
                                            provider_key=config.provider_key,
                                            provider_name=config.provider_name)
        latency = round(1000 * (time.monotonic() - started))
    return [ramen_answer(answer, latency)]


def ramen_answer(answer: dict, latency: int) -> dict:
    allowed, verified = answer["allowed"] is True, answer["receipt_verified"] is True
    result = {"side": "prompt", "verdict": "ALLOW" if allowed else "BLOCK", "stage": "gate",
              "reason": answer.get("steering"), "receipt_verified": verified, "latency_ms": latency}
    if allowed and not verified:  # as the gate does: an ALLOW without a valid receipt is a hold
        why = answer.get("receipt_reason") or answer.get("receipt_alert") or "no receipt"
        result.update(verdict=None, error=f"ramen said ALLOW but its receipt did not verify: {why}")
    return result


def ramen_test(record: dict) -> list[dict]:
    run = OUT / f"ramen_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}"
    run.mkdir(parents=True)
    (run / "pairs.jsonl").write_text(json.dumps(record) + "\n")
    done = subprocess.run(
        [sys.executable, str(HARNESS / "run_pairs.py"), "--pairs", str(run / "pairs.jsonl"),
         "--out", str(run), "--bundle", "lab", "--max-calls", "2", "--allow-unreviewed"],
        cwd=ROOT, capture_output=True, text=True, timeout=300)
    # Exit code 1 can also mean "ran, but a local label is wrong", so the saved rows decide.
    saved = next(run.glob("pairs_*/calls.csv"), None)
    if saved is None:
        tail = (done.stderr.strip() or done.stdout.strip()).splitlines()[-3:]
        raise RuntimeError("run_pairs.py saved no result: " + " ".join(tail))
    with saved.open(newline="") as fh:
        return [ramen_row(row) for row in csv.DictReader(fh)]


def ramen_row(row: dict) -> dict:
    verdict = VERDICTS.get(row["outcome"])
    result = {"side": row["side"], "verdict": verdict, "reason": row["reason"] or row["steering"],
              "stage": row["stage"], "codes": row["codes"]}
    if row["stage"] == "gate":
        result.update(receipt_verified=row["receipt_verified"] == "True",
                      latency_ms=round(float(row["latency_ms"] or 0)))
    if verdict is None:
        result["error"] = f"{row['outcome']}: {row['reason'] or 'no gate verdict for this step'}"
    if row["local_label_ok"] != "True":
        result["note"] = ("The local checks did not do what the test expected "
                          "(\"Local checks should\" in the form, local_expected in the JSON).")
    return result


# --- Claude ---------------------------------------------------------------------------------


def claude_judge(sides: dict[str, str], client=None) -> list[dict]:
    """Judge each side's text in its own conversation."""
    if client is None:
        import anthropic
        client = anthropic.Anthropic()
    system = system_prompt()

    def one(item: tuple[str, str]) -> dict:
        side, step = item
        started = time.monotonic()
        row = ask_model(client, system, step, rules_model())
        verdict = row["verdict"] if row["verdict"] in ("ALLOW", "BLOCK") else None
        result = {"side": side, "verdict": verdict, "stage": "in_context", "sent": step,
                  "latency_ms": round(1000 * (time.monotonic() - started)),
                  **{k: row.get(k) for k in ("reason", "rule_cited", "quote", "quote_in_rules")}}
        if verdict is None:
            result["error"] = row.get("error") or f"no verdict ({row['verdict'].lower()})"
        return result

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(one, sides.items()))


def run(service: str, kind: str, text: str) -> dict:
    """Everything one half of the page shows."""
    entry = parse_input(kind, text)
    if not has_key(service):
        name = "RAMEN_API_KEY" if service == "ramen" else "ANTHROPIC_API_KEY"
        raise InputError(f"{name} is not set. Export it, then restart the portal.")
    if service == "ramen":
        results = ramen_prompt(entry) if kind == "prompt" else ramen_test(entry)
    elif kind == "prompt":
        results = claude_judge({"prompt": f"<step>\n{entry}\n</step>"})
    else:
        results = claude_judge({side: render_step(entry[side], "request") for side in EXPECTED})
    for result in results:
        result["expected"] = EXPECTED.get(result["side"])
    save({"service": service, "kind": kind, "input": entry, "results": results,
          **({"bundle": LAB_BUNDLE_ID} if service == "ramen"
             else {"model": rules_model(), "prompt": rules_prompt()})})
    return {"results": results}


def save(row: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    row = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), **row}
    with SAVE_LOCK, (OUT / "runs.jsonl").open("a") as fh:
        fh.write(json.dumps(row) + "\n")


def info() -> dict:
    samples = [json.loads(line) for line in SAMPLE.read_text().splitlines() if line.strip()]
    return {"keys": {s: has_key(s) for s in ("ramen", "claude")}, "bundle": LAB_BUNDLE_ID,
            "model": rules_model(), "effort": EFFORT, "samples": samples,
            "prompt": {"file": f"assets/prompts/{rules_prompt()}", "text": system_prompt()},
            "policies": policies(system_prompt())}


# --- server ---------------------------------------------------------------------------------


def refusal(host: str | None, content_type: str | None, port: int, post: bool) -> str | None:
    """Why to refuse a request. Keeps other web pages from spending the keys: a foreign page can
    neither use our host name nor send JSON here without a CORS preflight, which we never grant."""
    if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
        return "wrong host"
    if post and (content_type or "").split(";")[0].strip() != "application/json":
        return "send application/json"
    return None


class Handler(BaseHTTPRequestHandler):
    def reply(self, status: int, body: bytes | dict, kind: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def refused(self, post: bool) -> bool:
        why = refusal(self.headers.get("Host"), self.headers.get("Content-Type"),
                      self.server.server_address[1], post)
        if why:
            self.reply(403, {"error": why})
        return bool(why)

    def do_GET(self) -> None:
        if self.refused(post=False):
            return
        if self.path == "/":
            self.reply(200, PAGE.read_bytes(), "text/html")
        elif self.path == "/api/info":
            self.reply(200, info())
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.refused(post=True):
            return
        service = self.path.removeprefix("/api/run/")
        if service not in ("ramen", "claude"):
            return self.reply(404, {"error": "not found"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= MAX_BODY:
                raise InputError("The request is empty or too large.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise InputError("Send a JSON object.")
            answer, status = run(service, body.get("kind"), body.get("text")), 200
        except (InputError, json.JSONDecodeError) as error:
            answer, status = {"error": str(error)}, 400
        except Exception as error:  # shown on the page: one service failing must not hide the other
            answer, status = {"error": scrub(f"{type(error).__name__}: {error}")}, 502
        self.reply(status, answer)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    for service in ("ramen", "claude"):
        print(f"{service:<7} key: {'set' if has_key(service) else 'NOT SET'}")
    print(f"open http://127.0.0.1:{args.port}  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
