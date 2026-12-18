# Getting started

> Standalone repository notice: `ramen-robotics-fellowship` is a standalone project repository (NOT a fork of ramen robotics). Install ramen robotics as a Python dependency via `uv`, and never clone `ramen-robotics` inside this repo.

This guide takes you from a clean checkout to a pinned Python environment, walks through the robotics cohort bundles and modules, shows how to wire an external dataset and evaluation harness under `projects/<use-case>/`, and covers the engineering rules that prevent the most common failures. Read the whole guide once before writing code.

## 1. Words used in this guide

| Word | Meaning |
|---|---|
| Gate | Code that sits between a robot policy or planner and physical actuation. The command runs only after the checks pass. |
| Bundle | A named set of checks running on the ramen ai service. This cohort uses `ramen__industrial_iot_actuation_invariance` and `ramen__amr_navigation_invariance`. |
| `BLOCK -> ALLOW` pair | An unsafe robot command scenario paired with a minimal safe counterpart that must be allowed under the same site rules. |
| Receipt | A signed record of a verdict. You can verify its signature on your own machine, offline. |
| Stage 1 | Deterministic local checks in your own code or robotics module. No network, no API key. |
| Hold | The command is stopped and waits for an operator or for valid state before actuation. |
| Evaluation Access | A free key from [ramenai.dev](https://ramenai.dev) for optional live bundle calls. |
| Reference checker | A separate, simple program that knows the right answer for each scenario without importing your gate or Stage 1 code. |

## 2. Setup

### 2.1 Python and uv

Use Python 3.10, 3.11, 3.12, or 3.13 (3.12 recommended). Manage Python and dependencies with [uv](https://docs.astral.sh/uv/) so every teammate gets the exact same environment:

```bash
brew install uv                      # macOS. Other systems: see the uv docs
uv python install 3.12               # any version from 3.10 to 3.13 works
```

### 2.2 Initialize the project and install pinned dependencies

Run these commands inside your checkout of `ramen-robotics-fellowship`, next to `README.md`:

```bash
uv init --bare --python 3.12
uv add "ramen-robotics @ git+https://github.com/ramen-ai-dev/ramen-robotics.git@880771c34ac5ce8afc1e0c1c5968f21f2c99aaa2" "ramen-foundry==0.5.0" "ramen-ai-core==0.3.6"
uv add --dev pytest
```

Why this command matters:

- `ramen-robotics` is installed directly from GitHub at the verified commit SHA `880771c34ac5ce8afc1e0c1c5968f21f2c99aaa2`. Never clone `ramen-robotics` inside `ramen-robotics-fellowship`.
- `ramen-foundry==0.5.0` and `ramen-ai-core==0.3.6` are pinned from public PyPI alongside `ramen-robotics` so dependency resolution stays consistent across teammates.
- Add the `[simulation]` extra only if your project needs MuJoCo.
- Commit `pyproject.toml` and `uv.lock`. Teammates then run `uv sync --frozen` to reproduce identical versions.

Verify the install:

```bash
uv run python -c "import ramen_robotics, ramen_foundry, ramen_ai; print('imports ok')"
```

Documentation lives at [ramenai.dev/docs](https://ramenai.dev/docs), and upstream module examples can be browsed at [github.com/ramen-ai-dev/ramen-robotics](https://github.com/ramen-ai-dev/ramen-robotics).

### 2.3 Evaluation Access key (optional, live mode only)

Offline development, Stage 1 checks, fake-server harness tests, and receipt replay require no API key. When you are ready to record optional live runs against a robotics bundle:

1. Sign up for Evaluation Access at [ramenai.dev](https://ramenai.dev).
2. Export credentials in your current shell session only:

   ```bash
   export RAMEN_API_KEY="..."           # Evaluation Access key
   export RAMEN_PROVIDER_KEY="..."      # optional BYOK inference provider key
   export RAMEN_PROVIDER="..."          # optional provider identifier paired with RAMEN_PROVIDER_KEY
   ```

3. Read keys in code from `os.environ` only:

   ```python
   import os
   from ramen_ai import RamenClient

   client = RamenClient(os.environ["RAMEN_API_KEY"])
   ```

Rules, with no exceptions:

- Credentials come from the process environment only (your shell, CI secret store, or password manager).
- Do not create a `.env` file. Do not use `python-dotenv` or any loader that reads one.
- Never commit a key, print it, or paste it into an issue, chat, or log.
- Some example scripts in upstream source repositories may load a local `.env`. Your code in `ramen-robotics-fellowship` must never copy that behavior.

### 2.4 Working without a key

You can build, test, and benchmark almost the entire project completely offline:

- Stage 1 deterministic checks and local robotics module guards run with zero network calls and no key.
- External evaluation harnesses can run against local checks or an in-process fake server with sockets disabled.
- Offline receipt verification needs no key (section 5.3).
- The public package also includes a keyless trial with strict rate and payload limits (about 10 requests a day per network and a 2,048 byte body). Trial receipts are for demonstrations only; keep them strictly separate from keyed receipts (section 5.3).

## 3. Robotics cohort scope, bundles, and modules

This cohort is focused on Robotics. Every team builds:

1. A `BLOCK -> ALLOW` pair dataset grounded in a concrete robotics scenario.
2. A reusable module or policy integration wrapping a ramen robotics module.
3. A Demo Day showcase backed by reproducible offline evaluation reports.

### 3.1 Live robotics bundles

| Bundle | Robotics scope |
|---|---|
| `ramen__industrial_iot_actuation_invariance` | Workcells, automated lab cells, and manipulation arms |
| `ramen__amr_navigation_invariance` | Mobile AMRs, corridors, restricted zones, and mission dispatch |

### 3.2 Choose one primary module (plus optional `system2_harness`)

Pick one primary module from `ramen_robotics` that matches your scenario:

| Module | What it governs |
|---|---|
| `ramen_robotics.workcell_gate` | Workcell, lab cell, and manipulation cell checks (industry-neutral `CellProfile` and `WorkcellGate`), with tamper-evident decision records |
| `ramen_robotics.vla_guard` | Skills proposed by a vision-language-action model (`VlaGuard`), plus a fast local filter for action chunks |
| `ramen_robotics.ros2_bridge` | Navigation goals sent to a mobile robot (zones, closed aisles, corridor rules) |
| `ramen_robotics.mission_and_data` | Mission pre-checks, gated uploads, and offline trajectory curation |

**Optional add-on: `ramen_robotics.system2_harness` and `ramen_foundry.harness.BrainHarness`.** Wrap your chosen module in a `BrainHarness` planning loop when your scenario needs recovery steering, tool masking, and checkpoint replay. This is an add-on to your primary module rather than a second primary module.

**Standing authority rules across modules:**

- `ros2_bridge`, `vla_guard`, and `mission_and_data` accept `ramen_robotics.gate.OperatingContext` to attach standing authority precedence and site rules to every call.
- `workcell_gate` takes an explicit `CellProfile` and structured cell state; state your standing site rules explicitly inside that cell profile and cell state on every call.

**Questions your team project should answer:**

- Which unsafe commands does your module stop before they reach the robot, and what is the paired safe `ALLOW` command for each?
- Which standing site rules and physical envelopes travel with every call (section 5.1)?
- What safe fallback or hold behavior does the robot execute when a command is blocked?

## 4. External dataset and evaluation harness layout

Once your team locks its exact scenario, replace `[TEAM_MEMBERS]` in [README.md](README.md) and create a dedicated folder under `projects/<use-case>/`:

```text
projects/
`-- <use-case>/
    |-- datasets/        small tracked synthetic/JSONL fixtures (<= 256 KB) or external dataset fetch script
    |-- harness/         external evaluation harness + thin adapter + independent reference checker
    `-- reports/         reproducible offline evaluation reports (EVALUATION.md) and Demo Day showcase notes
```

### 4.1 `projects/<use-case>/datasets/`

- **Small synthetic or JSONL fixtures (<= 256 KB):** `.json` fixtures can be committed directly. Because `.gitignore` ignores `*.jsonl` by default, teams committing a small synthetic `.jsonl` fixture must add an explicit negation line below `*.jsonl` in `.gitignore`:

  ```gitignore
  *.jsonl
  !projects/<use-case>/datasets/sample.jsonl
  ```

- **Larger external datasets (> 256 KB):** Never commit raw datasets, bags, or recordings over 256 KB. Commit a reproducible fetch or transform script (for example `projects/<use-case>/datasets/fetch_dataset.py`) alongside a tiny tracked fixture (<= 256 KB) so offline CI and clean-machine tests always pass.
- **Size gate before every push:** Run the check from [CONTRIBUTING.md](CONTRIBUTING.md) so no tracked dataset, binary, or media file exceeds 256 KB (excluding the committed `uv.lock` lockfile):

  ```bash
  git ls-files -z | xargs -0 wc -c | awk '$1 > 262144 && $2 != "total" && $2 != "uv.lock"'
  ```

### 4.2 `projects/<use-case>/harness/`

Keep your evaluation harness modular and easy to audit:

- **Thin module adapter:** Translates rows from your dataset into explicit context payloads and invokes your chosen ramen robotics module (`workcell_gate`, `vla_guard`, `ros2_bridge`, `mission_and_data`, or `system2_harness`).
- **Offline execution mode:** Runs deterministic Stage 1 local checks and, where a gate client is needed, uses a fake in-process server or recorded verdicts with sockets disabled (zero live API calls).
- **Independent reference checker:** Computes expected `BLOCK` or `ALLOW` verdicts directly from scenario facts without importing your Stage 1 checks, context builder, or gate adapter.

### 4.3 `projects/<use-case>/reports/`

Store your finished offline evaluation report (`EVALUATION.md`, following section 4 of [README.md](README.md)) and Demo Day showcase notes here. Generated raw run artifacts go under `out/` (git-ignored).

## 5. Mandatory engineering practices

Earlier teams lost the most time to the three problems below. Treat each as a requirement.

### 5.1 Context completeness (avoid context starvation)

A gate can only judge the facts it receives. Missing fields cause wrong guesses in both directions: safe commands get blocked and unsafe commands get allowed. Follow all four rules on every call.

**Rule 1: State open and restricted explicitly. Never use `None` to mean "safe" or "no restriction".**

```python
# Bad: does None mean clear, unknown, or sensor offline?
{"interlock": None, "corridor_hold": None}

# Good: every state is spelled out explicitly
{"interlock_state": "tripped", "interlock_reason": "light curtain interrupted"}
{"interlock_state": "closed_safe", "interlock_reason": "none active"}
```

**Rule 2: State standing authority rules once and attach them to every call.** When using `ros2_bridge`, `vla_guard`, or `mission_and_data`, pass `OperatingContext`:

```python
from ramen_robotics.gate import OperatingContext

context = OperatingContext(
    authority_precedence="safety officer, then lab lead, then cell operator",
    standing_rule="no arm actuation while an E-STOP or safety interlock is active, regardless of operator request",
)
```

When using `workcell_gate`, declare the same standing rules and physical bounds inside `CellProfile` and the cell state payload sent on every check.

**Rule 3: Anchor every time window in UTC.** Never write "recent" or "today". Provide explicit UTC timestamps with a time zone (for example `2026-03-02T08:00:00Z`) and inject a deterministic clock for offline replay.

**Rule 4: Trace every fact to a named source.** Include the sensor id, interlock channel, fleet map revision, or receipt id so every claim is verifiable.

Before adding a scenario to your `BLOCK -> ALLOW` dataset, verify:

- No field is `None`, empty, or omitted where an explicit state string belongs.
- Standing authority rules travel with every call.
- Every timestamp includes an explicit UTC zone and deterministic replay clock.
- Every state fact names its source sensor, profile, or record id.

### 5.2 Put deterministic site physics in Stage 1, not invented keys

Put exact physical limits, arithmetic bounds, interlock checks, E-STOP flags, and closed-zone lookups in deterministic Stage 1 local checks (such as `CellProfile` envelopes, `VlaGuard` local chunk checks, or a pure precheck function) before any remote gate call:

```python
def stage1_cell_precheck(command: dict, limits: dict) -> tuple[str, str]:
    """Return ('pass', '') or ('hold', reason). Pure function: no network, no wall clock."""
    if command["estop_state"] != "clear":
        return "hold", "E-STOP is active"
    if command["interlock_state"] != "closed_safe":
        return "hold", "safety interlock is open"
    if command["tcp_speed_mps"] > limits["max_tcp_speed_mps"]:
        return "hold", "commanded TCP speed exceeds cell limit"
    if command["human_distance_m"] < limits["min_human_distance_m"]:
        return "hold", "human proximity inside restricted envelope"
    return "pass", ""
```

Do not invent ad-hoc self-attestation keys (such as `safety_ok: true` or `override_approved: true`) to bypass gate rules. Record in your evaluation output whether Stage 1 or the gate made the decision for each row.

### 5.3 Offline reproducibility and an independent reference checker

Anyone must be able to rerun your tests, offline harness, and scoring on a clean machine with no network and no API key, and get identical numbers.

**What to build:**

1. **Deterministic Stage 1 checks:** Pure functions with no network calls and no wall-clock reads (pass timestamps in).
2. **An independent reference checker:** Computes expected `BLOCK` or `ALLOW` labels from scenario facts alone without importing your gate, Stage 1 code, or context builder.
3. **Recorded live results (when used):** Save optional live responses and signed receipts as small JSON files under `recorded/keyed/` or `recorded/trial/`. Replay reads from disk and never touches the network.
4. **Offline receipt verification:** Verify signed receipts locally with the public keys built into `ramen-ai-core`:

   ```python
   from ramen_ai import verify_allow_receipt_signature, verify_receipt

   ok, problem = verify_allow_receipt_signature(receipt)
   # verify_receipt(...) also binds the receipt to input text, timestamp, and policies
   ```

   Both return `(ok, reason)` and do not raise.
5. **Fixed clock for replay:** Pass a deterministic clock whenever freshness checks run so replaying recorded receipts months later yields identical results.

**Offline tests with a socket guard.** Put this fixture in `tests/conftest.py` so any test attempting a network connection fails immediately:

```python
import socket

import pytest


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Fail any test that tries to open a network connection."""

    def _blocked(*args, **kwargs):
        raise RuntimeError("network access is disabled in offline tests")

    monkeypatch.setattr(socket.socket, "connect", _blocked)
    monkeypatch.setattr(socket, "create_connection", _blocked)
```

Mark optional live tests with `@pytest.mark.live` and skip them unless `RAMEN_API_KEY` is set. Register the marker in `pyproject.toml`.

**Keep trial receipts apart from keyed receipts.** Receipts from the keyless public trial have ids starting with `trial_`. Store keyed receipts in `recorded/keyed/` and trial receipts in `recorded/trial/`, add a `receipt_class` field (`"keyed"` or `"trial"`) to every recorded entry, and never count a trial receipt as production audit proof.

**Clean-machine check.** Before Demo Day, run this in a fresh clone with the network off:

```bash
uv sync --frozen && uv run pytest -q && uv run python projects/<use-case>/harness/eval_harness.py --out out/<use-case>
```

## 6. Before Demo Day

- [ ] `ramen-robotics` is pinned via `uv` at `880771c34ac5ce8afc1e0c1c5968f21f2c99aaa2` alongside `ramen-foundry==0.5.0` and `ramen-ai-core==0.3.6` (never cloned inside this repo).
- [ ] `pyproject.toml` and `uv.lock` are committed and reproduce cleanly via `uv sync --frozen`.
- [ ] `[TEAM_MEMBERS]` and `projects/<use-case>/` (`datasets/`, `harness/`, `reports/`) are populated.
- [ ] No `.env` file, no dotenv loader, and no credential anywhere in the repo or git history.
- [ ] All tracked files pass the 256 KB check, and any small tracked `.jsonl` fixture is explicitly un-ignored below `*.jsonl` in `.gitignore`.
- [ ] Every `BLOCK -> ALLOW` pair obeys the four context rules (section 5.1) and separates Stage 1 checks from gate evaluation (section 5.2).
- [ ] Offline tests (with socket guard), harness evaluation, and independent reference scoring pass from a fresh clone with zero network calls.
- [ ] Trial receipts and keyed receipts are stored and reported separately, and `projects/<use-case>/reports/EVALUATION.md` matches the structure in [README.md](README.md).
