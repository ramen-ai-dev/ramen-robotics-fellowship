# Getting started

This guide takes you from an empty folder to a working project skeleton, then helps you pick one fellowship track and avoid the mistakes that cost earlier teams the most time. Read the whole thing once before you write code. Section 4 matters most.

## 1. Words used in this guide

| Word | Meaning |
|---|---|
| Gate | Code that sits between an agent and a real action. The action runs only after the checks pass. |
| Bundle | A named set of checks that runs on the ramen ai service, for example `ramen__shield_core_it`. |
| Receipt | A signed record of a verdict. You can check its signature on your own machine, offline. |
| Stage 1 | Checks that run in your own code. Deterministic. No network, no key. |
| Hold | The action is stopped and waits for a person or for more evidence. |
| Evaluation Access | A free key from [ramenai.dev](https://ramenai.dev) for trying the live service. |
| Reference checker | A separate, simple program that knows the right answer for each test scenario. |

## 2. Setup

### 2.1 Python and uv

You need Python 3.10, 3.11, 3.12, or 3.13. The pinned packages do not list support for other versions. Use [uv](https://docs.astral.sh/uv/) to manage Python and dependencies so every teammate gets the same environment.

```bash
brew install uv                      # macOS. Other systems: see the uv docs
uv python install 3.12               # or any version from 3.10 to 3.13
```

### 2.2 Create the project and install the public packages

Run this inside your project repo, next to the README:

```bash
uv init --bare --python 3.12         # creates pyproject.toml only
uv add "ramen-foundry==0.5.0" "ramen-ai-core==0.3.6"
uv add --dev pytest
```

Both packages come from public PyPI. Commit `pyproject.toml` and `uv.lock`. Teammates then run `uv sync --frozen` and get identical versions.

Check the install:

```bash
uv run python -c "import ramen_foundry, ramen_ai; print('imports ok')"
```

Documentation is at [ramenai.dev/docs](https://ramenai.dev/docs).

### 2.3 Evaluation Access key

1. Sign up for Evaluation Access at [ramenai.dev](https://ramenai.dev).
2. Put the key in your shell for the current session:

   ```bash
   export RAMEN_API_KEY="..."        # paste your own key here, in your terminal only
   ```

3. Read it in code from the process environment:

   ```python
   import os
   from ramen_ai import RamenClient

   client = RamenClient(os.environ["RAMEN_API_KEY"])
   ```

Rules, with no exceptions:

- The key comes from the process environment only. Use your shell, your CI secret store, or a password manager.
- Do not create a `.env` file. Do not use `python-dotenv` or any other loader that reads one.
- Never commit a key, print it, or paste it into an issue, a chat, or a log.

Some example scripts inside the ramen foundry source repository can read a local `.env`. Your project code must not copy that behavior.

### 2.4 Working without a key

You can build and test most of your project with no account:

- Stage 1 checks run locally with no key and no network.
- Offline receipt verification needs no key (see section 4.3).
- The public package has a keyless trial with strict limits (about 10 requests a day per network and a 2,048 byte request body). Trial receipts are for demonstrations only. See section 4.3 for how to keep them apart from real evidence.

## 3. Pick one track

Choose exactly one. Each track lists its building blocks, a first step, and the questions your project should answer.

### Track A: Logistics dispatch and safety-hold release

**Goal.** Decide whether a held shipment or dispatch may be released. The release must be backed by evidence that is bound to that shipment, that record type, and that exact document.

**Building blocks**

- `ProvenanceGateAgent` from `ramen-foundry`. It gates the tools `release_report` and `submit_filing`. Map "release a safety hold" onto `release_report`.
- `BrainHarness` from `ramen_foundry.harness`. It runs the agent loop (plan, propose an action, receive the verdict, recover) and does not need a particular agent framework.
- Bundle `ramen__compliance_provenance_invariance`. It judges the release.
- Bundle `ramen__shield_core_it`. It gates the agent's IT-style steps (reading files, listing directories). An allowed step produces a receipt, and those receipts become evidence for the release.

**How the gate works.** Every evidence item is a receipt plus the exact text it was issued for. Before any network call, the agent checks that each receipt is genuine, fresh, unique, and bound to the same `subject_id`, `record_type`, and `artifact_sha256` as your request. The agent then writes the `verifier_report` itself. If your call includes its own `verifier_report`, the call is blocked as self-attestation.

**First step**

```python
import os

from langchain_core.tools import tool
from ramen_ai import RamenClient
from ramen_foundry import ProvenanceGateAgent

REPLAY_NOW = 1_767_225_600.0  # fixed time in epoch seconds, used only when replaying recorded runs


@tool
def release_report(
    record_type: str,
    subject_id: str,
    artifact_sha256: str,
    evidence: list[dict],
    verifier_report: dict | None = None,
) -> str:
    """Release a safety hold on a shipment (simulated: records the release only)."""
    return f"[simulated] released {subject_id}"


agent = ProvenanceGateAgent(
    client=RamenClient(os.environ["RAMEN_API_KEY"]),
    tools={"release_report": release_report},
    token_required_record_types=["safety_hold_release"],   # your own record type name
    clock=lambda: REPLAY_NOW,   # replay only. Leave out for live runs (the real clock is the default)
    compact_evidence=True,      # smaller request, same verification
)

command = agent.execute("release_report", {
    "record_type": "safety_hold_release",
    "subject_id": "shipment-0042",
    "artifact_sha256": "<sha256 of the release document>",
    "evidence": [{"payload": "<exact text>", "receipt": {}}],   # receipts from earlier allowed steps
})
```

Two settings matter here:

- `clock=` makes freshness checks repeatable. By default a receipt older than 24 hours is rejected. A fixed clock lets you replay recorded receipts months later and get the same answer.
- `compact_evidence=True` replaces each evidence item with the facts read from the verified signed bytes (`receipt_id`, `kid`, `issued_at`, `payload_hash`, `verified`). Every receipt is still fully verified first. Use it to keep requests small. Keep the full receipts in your own records.

**Questions your project should answer**

- Which real-world holds exist (damaged goods, temperature excursion, missing paperwork), and what evidence ends each one?
- What does your Stage 1 check reject before the gate is ever called (section 4.2)?
- Which cases should stay held even with valid receipts?

### Track B: FinTech, banking, and claims governance

**Goal.** Move money or settle a claim only when the state of the books allows it. These gates keep state: they read facts from a ledger you provide, not from the request.

**Building blocks (from `ramen_foundry.fintech`, `ramen-foundry==0.5.0`)**

| Gate | Use it for | Holds, among other things |
|---|---|---|
| `LedgerSpendGate` | Payments against limits and approvals | Spend over its limits, missing vendor or approval records, duplicate requests, a stale ledger |
| `ClaimsAdjudicationGate` | Settling insurance-style claims | Missing policy or inspection, exclusions, exhausted aggregate limits |
| `WireExecutionGate` | Wire transfers | Unknown beneficiary or corridor, over-limit or rolling total, missing or reused callback |
| `CreditAdverseActionGate` | Notices when credit is declined | Unregistered model, missing or unlisted reasons, prohibited attributes |

- `BrainHarness` from `ramen_foundry.harness` drives the agent loop in front of whichever gate you choose.
- The package carries no vendor names, account numbers, limits, reason codes, or exclusion lists. You supply every one of them. Your scenario data is your own work.

**First step.** Pick the single gate that matches your scenario. Create its ledger (the package ships SQLite ledgers) and load your own limits and records. Run the gate's local checks first, with no key. Then connect the live bundle.

```python
from ramen_foundry.fintech import (
    ClaimsAdjudicationGate,
    CreditAdverseActionGate,
    LedgerSpendGate,
    WireExecutionGate,
)
```

The source repository at [github.com/ramen-ai-dev/ramen-foundry](https://github.com/ramen-ai-dev/ramen-foundry) has an `examples/` folder and a README table for each gate. Read the table for your gate before designing scenarios.

**Questions your project should answer**

- What does the ledger say that the request does not? (Context completeness, section 4.1.)
- Which holds are exact arithmetic or lookups, and so belong in Stage 1?
- How do you prove a replayed duplicate is refused?

### Track C: Robotics (strictly one module)

**Goal.** Put a safety gate in front of one robot behavior, using one module from [github.com/ramen-ai-dev/ramen-robotics](https://github.com/ramen-ai-dev/ramen-robotics).

**Choose exactly one module**

| Module | What it governs |
|---|---|
| `ros2_bridge` | Navigation goals sent to a mobile robot (zones, closed aisles) |
| `vla_guard` | Skills proposed by a vision-language-action model, plus a fast local filter for action chunks |
| `workcell_gate` | Workcell and application checks, with a tamper-evident record of decisions |
| `mission_and_data` | Mission pre-checks and gated uploads, plus offline trajectory curation |

"One module" means your project builds on and extends one of these four. Do not combine two.

**Optional add-on: `system2_harness`.** It wraps the chosen module in a `BrainHarness` planning loop with recovery steering, tool masking, and checkpoint replay. It is an add-on to your one module, not a second module. Its live bundle, `ramen__industrial_iot_actuation_invariance`, is available on free bring-your-own-key (BYOK) Evaluation Access. Set these in your shell:

```bash
export RAMEN_API_KEY="..."           # Evaluation Access key
export RAMEN_PROVIDER_KEY="..."      # your own key for the inference provider
export RAMEN_PROVIDER="..."          # optional: provider name, paired with the provider key
```

Set them in the shell only, with the same rules as section 2.3. The system2 demo has a mode with no calls at all: `python demos/system2_harness_demo/cli.py --local`.

**Install.** `ramen-robotics` is not on PyPI. Install it from GitHub and pin a full commit so everyone gets the same code:

```bash
uv add "ramen-robotics @ git+https://github.com/ramen-ai-dev/ramen-robotics.git@<full-commit-sha>"
```

This pulls compatible `ramen-foundry` and `ramen-ai-core` versions, so keep your two pins from section 2.2. Add the `[simulation]` extra only if you need the MuJoCo simulator. Clone the repo once to read `docs/ONBOARDING.md` and run the demos in `demos/`.

**Questions your project should answer**

- Which unsafe commands can this module stop before they reach the robot?
- Which standing site rules must travel with every call (section 4.1, rule 2)? `ros2_bridge`, `vla_guard`, and `mission_and_data` accept a `ramen_robotics.gate.OperatingContext` for this. `workcell_gate` does not, so state the rules in the cell state you send.
- What does the robot do while a command is held?

## 4. Mandatory engineering practices

Earlier teams lost the most time to the three problems below. Treat each as a requirement.

### 4.1 Context completeness (avoid context starvation)

A gate can only judge what it is sent. When the payload is missing facts, the gate guesses, and it guesses wrong in both directions: it blocks safe actions and allows unsafe ones. Follow these four rules for every call.

**Rule 1: State open and restricted explicitly. Never use a null to mean "no restriction".**

```python
# Bad: does "None" mean unrestricted, unknown, or forgotten?
{"hold": None}

# Good: both cases are spelled out
{"hold_state": "restricted", "hold_reason": "temperature excursion"}
{"hold_state": "open", "hold_reason": "none on record"}
```

**Rule 2: State the standing authority rules, once, and send them with every call.** If your site ranks who can override whom, or has a standing restriction, write it in plain words. In Track C, the `ros2_bridge`, `vla_guard`, and `mission_and_data` modules accept `ramen_robotics.gate.OperatingContext` for this:

```python
from ramen_robotics.gate import OperatingContext

context = OperatingContext(
    authority_precedence="safety officer, then shift supervisor, then dispatcher",
    standing_rule="no release while a safety hold is open, whatever the dispatcher says",
)
```

The other tracks have no such class. Define a small frozen dataclass with the same two fields and attach it to every call.

**Rule 3: Anchor every time window.** Never write "recent", "today", or "within the last day". Give absolute start and end times in UTC with a time zone, plus the time the decision is made, for example `2026-03-02T08:00:00Z`. Inject a clock so a replay uses the same "now" as the original run.

**Rule 4: State where every fact came from.** Name the source system, the ledger snapshot or record id, and the receipt id. Never send a bare payload that lacks the ledger or world context the decision depends on. A claim of "inspection passed" with no inspection id cannot be checked.

Before each new scenario, check the payload against this list:

- Is any field null, empty, or missing where a state name should be?
- Does the call carry the standing rules?
- Does every time reference have a start, an end, and a zone?
- Can every fact be traced to a named source?

### 4.2 Site rules and `verifier_report` (Track A)

`ProvenanceGateAgent` builds its own `verifier_report` from the receipts it verified, and it states `"status": "valid"` only when they check out. The bundle was built to judge that evidence chain. It was not built to judge your site's local rules.

Do not invent extra keys such as `period_ok`, `scope_ok`, or `hold_cleared` to carry local rules into the call. They compete with `verifier_report`, and the agent blocks any caller-supplied report as self-attestation. They also make the verdict depend on fields no one has tested.

Put each local rule in one of two places:

1. **A Stage 1 precheck in your own code**, run before the gate. It is deterministic and testable offline. Use it for rules such as a reporting period boundary, a distribution scope, or a local logistics hold.
2. **Explicit context sent with the call**, stated in plain words (section 4.1, rule 2), when the rule changes how the evidence should be read.

```python
def stage1_precheck(request: dict, site: dict) -> tuple[str, str]:
    """Return ("pass", "") or ("hold", reason). Pure function: no network, no clock."""
    if request["period_end"] > site["period_closed_through"]:
        return "hold", "reporting period is still open"
    if request["distribution"] not in site["allowed_distribution"]:
        return "hold", "recipient is outside the approved distribution scope"
    return "pass", ""

# Call the gate only when stage1_precheck returns "pass".
```

Record which layer decided each case. The evaluation report asks for it.

### 4.3 Offline reproducibility and an independent reference checker

Anyone must be able to rerun your replay and scoring on a clean machine, with no internet and no paid ramen ai account, and get the same numbers. Build for this from day one.

**What to build**

1. **Deterministic Stage 1 checks.** Pure functions with no network and no wall-clock reads. Pass time in.
2. **An independent reference checker.** A separate, simple program that computes the right answer for every scenario from the scenario's own facts. It must not import your gate, your Stage 1 code, or your context builder. If it shares code with the system under test, it will share its bugs, and your score will mean nothing.
3. **Recorded live results.** When you run live, save the responses and receipts as small JSON files under `recorded/`. Replay reads them. Replay never calls the network.
4. **Offline receipt verification.** Verify signatures on your machine with the public keys built into `ramen-ai-core`:

   ```python
   from ramen_ai import verify_allow_receipt_signature, verify_receipt

   ok, problem = verify_allow_receipt_signature(receipt)   # signature and ALLOW verdict only
   # verify_receipt(...) also binds the receipt to the original input text, time, and policies
   ```

   Both return `(ok, reason)` and do not raise.
5. **A fixed clock** (section 3, Track A) so receipt freshness does not depend on today's date.

**Offline tests with a socket guard.** Put this in `tests/conftest.py`. Any test that tries to open a network connection fails:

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

Mark the few live tests with `@pytest.mark.live` and skip them unless `RAMEN_API_KEY` is set. Register the marker in `pyproject.toml`.

**Keep trial receipts apart from production proof.** Receipts from the keyless public trial have ids that start with `trial_`. They are for demonstrations. `ProvenanceGateAgent` refuses them as evidence unless you pass `allow_trial_receipts=True`.

- Store keyed and trial receipts in separate folders (`recorded/keyed/`, `recorded/trial/`).
- Add a `receipt_class` field (`"keyed"` or `"trial"`) to every recorded result.
- Set `allow_trial_receipts=True` only in code paths clearly labelled as trial or demo.
- Never count a trial receipt in a headline number or call it audit evidence.

**Clean-machine check.** Before every demo, run this in a fresh clone with the network off:

```bash
uv sync --frozen && uv run pytest -q && uv run python scripts/replay.py --out out/replay && uv run python scripts/score.py --run out/replay
```

## 5. Before your first demo

- [ ] One track chosen. In Track C, one module only.
- [ ] `pyproject.toml` and `uv.lock` committed, with both public packages pinned.
- [ ] No `.env`, no dotenv loader, no key anywhere in the repo or its history.
- [ ] Every scenario passes the four context rules (section 4.1).
- [ ] Local site rules live in Stage 1 or in explicit context, not in invented keys (section 4.2).
- [ ] Replay and scoring run offline from a fresh clone. A reference checker that shares no code with your gate produces the expected answers.
- [ ] Trial receipts and keyed receipts are stored and reported separately.
- [ ] README placeholders are filled in and the evaluation report follows the structure in the README.
