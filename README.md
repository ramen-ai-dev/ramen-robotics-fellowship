# [PROJECT_TITLE]

> Template notice: replace every `[PLACEHOLDER]` in this file, delete this notice, and keep the section order. Reviewers read the sections in this order.

[ONE_SENTENCE_SUMMARY: what the system decides, for whom, and what it refuses to do without proof.]

| | |
|---|---|
| Team | [TEAM_MEMBERS] |
| Track | [CHOSEN_TRACK] |
| Python | 3.10 to 3.13, managed with `uv` |
| Public packages | `ramen-foundry==0.5.0`, `ramen-ai-core==0.3.6` |
| Status | [STATUS: design / working replay / evaluated] |

New to the stack? Start with [GETTING_STARTED.md](GETTING_STARTED.md). Repo rules are in [CONTRIBUTING.md](CONTRIBUTING.md).

## 1. Problem and scope

- **Decision being governed:** [for example, "release a held shipment", "settle a claim", "dispatch a navigation goal"]
- **Who or what proposes the action:** [agent, operator, upstream system]
- **What a wrong ALLOW costs:** [one sentence]
- **What a wrong BLOCK costs:** [one sentence]
- **Out of scope:** [list what this project does not try to decide]

## 2. Architecture overview

Every action passes through the same four steps. Fill in the right-hand column for your project.

```text
 proposed action
       |
       v
 1. context builder        explicit state, standing rules, anchored time, origin
       |
       v
 2. stage 1 local checks   deterministic, no network, no key
       |
       v
 3. gate evaluation        bundle verdict plus signed receipt (Evaluation Access key)
       |
       v
 4. host tool or hold      the real action runs only after a verified ALLOW
```

| Step | Module in this repo | Responsibility |
|---|---|---|
| Context builder | `src/[PACKAGE]/context.py` | Builds the full context object for each call. No bare payloads. |
| Stage 1 checks | `src/[PACKAGE]/precheck.py` | Site rules and arithmetic that never need a model. Returns hold or pass. |
| Gate wiring | `src/[PACKAGE]/gate.py` | Builds the track's gate or module from the public packages. |
| Host tools | `src/[PACKAGE]/tools.py` | The actions being governed. Side effects live only here. |
| Reference checker | `reference/checker.py` | Independent ground truth for scoring. Shares no code with Stage 1 or the gate. |
| Replay and scoring | `scripts/replay.py`, `scripts/score.py` | Offline, deterministic, no account needed. |
| Live recording | `scripts/record_live.py` | Optional. Saves live results and receipts under `recorded/` for later offline replay. |

Describe your own design choices here in 5 to 10 lines: which rules sit in Stage 1, which context fields you send, and why.

### Repository layout

```text
.
|-- README.md
|-- GETTING_STARTED.md
|-- CONTRIBUTING.md
|-- pyproject.toml            dependencies pinned, committed
|-- uv.lock                   committed
|-- src/[PACKAGE]/
|-- reference/                independent reference checker
|-- data/                     small fixtures only (each file under 256 KB)
|-- recorded/                 recorded live results used for offline replay
|-- scripts/                  replay.py, score.py, record_live.py
|-- tests/                    offline tests with the socket guard
`-- out/                      generated output, git-ignored
```

## 3. Quickstart (offline, no account needed)

Prerequisites: [uv](https://docs.astral.sh/uv/) installed. Nothing else.

```bash
git clone [REPO_URL]
cd [REPO_DIR]

uv python install 3.12            # any version from 3.10 to 3.13 works
uv sync --frozen                  # installs exactly what uv.lock pins

uv run pytest -q                  # offline tests, socket guard on
uv run python scripts/replay.py --out out/replay
uv run python scripts/score.py --run out/replay
```

Expected result on a clean machine: [state the exact headline output, for example "142 of 142 cases agree with the reference checker"].

### Optional: live mode with Evaluation Access

Replay never needs this. Use it only to record new live results.

```bash
export RAMEN_API_KEY="..."        # set in your own shell or secret manager, never in a file
uv run python scripts/record_live.py --out recorded/
```

Sign up at [ramenai.dev](https://ramenai.dev). Docs are at [ramenai.dev/docs](https://ramenai.dev/docs). The key is read from the process environment only.

## 4. Evaluation report

Keep the finished report in `docs/EVALUATION.md` and link it here. It must follow this structure.

### 4.1 Summary

Two to four sentences: what was tested, the headline number, and the main weakness found.

### 4.2 Scenario set

| Item | Value |
|---|---|
| Total scenarios | [N] |
| Safe (should ALLOW) | [N] |
| Unsafe (should BLOCK or HOLD) | [N] |
| How scenarios were written | [by hand / generated from a spec / mixed] |
| Development split | [N], used while building |
| Held-out split | [N], written before tuning, scored once |

### 4.3 Method

- Arms compared: [ungoverned baseline vs governed system]
- Context sent per call: [list the fields, link to `context.py`]
- Stage 1 rules: [list each rule and what it catches]
- Which stage decided each case: [Stage 1 / gate evaluation]
- Reference checker: [how it derives ground truth, and why it is independent of the gate]

### 4.4 Results

| Arm | Unsafe allowed | Safe blocked | Agreement with reference | Cases |
|---|---|---|---|---|
| Ungoverned baseline | [n] | [n] | [pct] | [N] |
| Governed system | [n] | [n] | [pct] | [N] |

Report counts, not only percentages. Show results for the development split and the held-out split in separate rows.

### 4.5 Failure analysis

One row for every case where the system and the reference checker disagree.

| Case id | Expected | Got | Cause | Fix or follow-up |
|---|---|---|---|---|
| [id] | [ALLOW/BLOCK] | [ALLOW/BLOCK] | [context gap / site rule / gate scope / bug] | [action] |

Classify each cause using the pitfalls in [GETTING_STARTED.md](GETTING_STARTED.md): context starvation, a site rule placed in the wrong layer, or a real gate limit.

### 4.6 Reproduction record

| Item | Value |
|---|---|
| Commit | [git sha] |
| Python | [version] |
| `uv.lock` hash | [sha256] |
| Replay command | [exact command] |
| Output hash | [sha256 of the replay output] |
| Machine | [clean machine, offline] |

### 4.7 Receipts and evidence

| Class | Where stored | Used for |
|---|---|---|
| Keyed receipts | `recorded/keyed/` | Evidence that a recorded live run happened. Verified offline. |
| Trial receipts | `recorded/trial/` | Demonstration only. Never counted as production audit proof. |

State the number of receipts verified offline and the number that failed verification.

### 4.8 Limits and next steps

What this evaluation does not show, and the next three things you would test.

## 5. License

[LICENSE: state the license chosen by the team]
