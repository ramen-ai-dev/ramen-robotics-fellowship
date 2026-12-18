# ramen-robotics-fellowship

> Standalone repository notice: `ramen-robotics-fellowship` is a standalone project repository (NOT a fork of ramen robotics). Install ramen robotics as a Python dependency via `uv`, and never clone `ramen-robotics` inside this repo.

Safety governance workspace for the robotics fellowship cohort, where teams pair external robotics datasets and evaluation harnesses with ramen robotics modules so unsafe robot actions are blocked before actuation and safe counterparts run with verifiable proof.

| | |
|---|---|
| Team | [TEAM_MEMBERS] |
| Cohort focus | Robotics (`BLOCK -> ALLOW` pair dataset + reusable module/policy integration + Demo Day showcase) |
| Live robotics bundles | `ramen__industrial_iot_actuation_invariance` (workcells, lab cells, manipulation arms), `ramen__amr_navigation_invariance` (mobile AMRs, corridors, missions) |
| Python | 3.10 to 3.13, managed with `uv` |
| Pinned packages | `ramen-robotics @ git+https://github.com/ramen-ai-dev/ramen-robotics.git@880771c34ac5ce8afc1e0c1c5968f21f2c99aaa2`, `ramen-foundry==0.5.0`, `ramen-ai-core==0.3.6` |
| Team workspace | `projects/<use-case>/` (replace `<use-case>` and `[TEAM_MEMBERS]` once your team locks its scenario) |

New to the stack? Start with [GETTING_STARTED.md](GETTING_STARTED.md). Repo rules are in [CONTRIBUTING.md](CONTRIBUTING.md).

## 1. Problem and scope

This cohort focuses exclusively on robotics governance across two live robotics bundles:

- `ramen__industrial_iot_actuation_invariance`: industrial workcells, automated lab cells, and manipulation arms.
- `ramen__amr_navigation_invariance`: mobile AMRs, corridors, restricted zones, and mission dispatch.

Each team delivers three artifacts under `projects/<use-case>/`:

1. A `BLOCK -> ALLOW` pair dataset capturing unsafe commands alongside minimal safe counterparts.
2. A reusable module or policy integration wrapping one primary ramen robotics module (`workcell_gate`, `vla_guard`, `ros2_bridge`, or `mission_and_data`, with optional `system2_harness`).
3. A Demo Day showcase backed by reproducible offline evaluation reports.

Cohort risk boundaries (teams specialize these in `projects/<use-case>/reports/`):

- **Decision being governed:** whether a proposed robot actuation, skill, navigation goal, or mission step may execute given live cell, corridor, or vehicle state.
- **Who or what proposes the action:** a VLA policy, mission planner, operator console, or upstream orchestration agent.
- **What a wrong ALLOW costs:** physical collision, speed or proximity violation, entry into a closed corridor, or actuation while a safety interlock or E-STOP is active.
- **What a wrong BLOCK costs:** unnecessary workcell or fleet downtime, stalled lab runs, and operator override fatigue.
- **Out of scope:** replacing certified hardware safety PLCs, physical light curtains, or hardwired E-STOP circuits.

## 2. Architecture and repository layout

Every governed robot action passes through the same four stages:

```text
 proposed robot command
       |
       v
 1. context builder        explicit state, standing rules, anchored UTC time, sensor/source provenance
       |
       v
 2. stage 1 local checks   deterministic site physics, interlocks, and limits (no network, no key)
       |
       v
 3. gate evaluation        robotics bundle verdict plus signed receipt (offline replay or Evaluation Access)
       |
       v
 4. actuation or hold      robot command executes only after a verified ALLOW
```

### Ready-to-use layout for external datasets and evaluation harnesses

Each team places its use-case files under `projects/<use-case>/` so external datasets and evaluation harnesses plug into ramen robotics with zero friction:

```text
.
|-- README.md
|-- GETTING_STARTED.md
|-- CONTRIBUTING.md
|-- .gitignore
|-- pyproject.toml                      pinned dependencies, committed once initialized
|-- uv.lock                             locked environment, committed once initialized
|-- projects/
|   `-- <use-case>/                     one directory per team scenario (teams replace <use-case>)
|       |-- datasets/                   small tracked synthetic/JSONL fixtures (<= 256 KB via .gitignore negation if .jsonl) or external dataset fetch script
|       |-- harness/                    external evaluation harness + thin adapter wrapping workcell_gate, vla_guard, ros2_bridge, mission_and_data, or system2_harness
|       `-- reports/                    reproducible offline evaluation reports and Demo Day showcase notes
|-- recorded/
|   |-- keyed/                          optional recorded keyed live verdicts and signed receipts
|   `-- trial/                          optional trial receipts kept separate from keyed proof
|-- tests/                              offline tests behind the socket guard (tests/conftest.py)
`-- out/                                generated replay and scoring output, git-ignored
```

| Path | Responsibility |
|---|---|
| `projects/<use-case>/datasets/` | Small tracked synthetic `.json` or `.jsonl` fixtures (<= 256 KB; add `!projects/<use-case>/datasets/sample.jsonl` below `*.jsonl` in `.gitignore` if `.jsonl`), or a reproducible fetch script for larger external datasets. |
| `projects/<use-case>/harness/` | External evaluation harness, thin adapter calling `workcell_gate`, `vla_guard`, `ros2_bridge`, `mission_and_data`, or `system2_harness`, and an independent reference checker that shares no code with Stage 1 or the gate. |
| `projects/<use-case>/reports/` | Offline evaluation report (`EVALUATION.md`), failure breakdown, reproduction hashes, and Demo Day showcase notes. |
| `recorded/` | Saved live responses and receipts split into `recorded/keyed/` and `recorded/trial/` for deterministic offline replay. |
| `tests/` | Offline pytest suite with sockets disabled by default so every CI and local run proves zero network calls. |

## 3. Quickstart (offline, no account needed)

Prerequisites: [uv](https://docs.astral.sh/uv/) installed and Python 3.10 to 3.13 (3.12 recommended).

### First-time project initialization

```bash
git clone https://github.com/ramen-ai-dev/ramen-robotics-fellowship.git
cd ramen-robotics-fellowship

uv python install 3.12
uv init --bare --python 3.12
uv add "ramen-robotics @ git+https://github.com/ramen-ai-dev/ramen-robotics.git@880771c34ac5ce8afc1e0c1c5968f21f2c99aaa2" "ramen-foundry==0.5.0" "ramen-ai-core==0.3.6"
uv add --dev pytest

uv run python -c "import ramen_robotics, ramen_foundry, ramen_ai; print('imports ok')"
```

Commit `pyproject.toml` and `uv.lock` after initialization. Never clone `ramen-robotics` inside this repository.

### Teammate sync and offline evaluation

Once `pyproject.toml`, `uv.lock`, and your team's `projects/<use-case>/` harness are committed, any teammate or reviewer reproduces the environment offline:

```bash
uv sync --frozen
uv run pytest -q
uv run python projects/<use-case>/harness/eval_harness.py --out out/<use-case>
```

Expected result on a clean machine: clean `uv` resolution with zero version conflicts, zero network sockets opened, and deterministic offline scores showing exact agreement counts against the independent reference checker across all `BLOCK -> ALLOW` pairs.

### Optional: live mode with Evaluation Access

Offline tests, local checks, and replay never require an API key. Use environment variables only when recording new live verdicts against `ramen__industrial_iot_actuation_invariance` or `ramen__amr_navigation_invariance`:

```bash
export RAMEN_API_KEY="..."           # Evaluation Access key (shell or CI secret store only)
export RAMEN_PROVIDER_KEY="..."      # optional BYOK inference provider key
export RAMEN_PROVIDER="..."          # optional provider identifier paired with RAMEN_PROVIDER_KEY
```

Sign up at [ramenai.dev](https://ramenai.dev). Docs are at [ramenai.dev/docs](https://ramenai.dev/docs). Never create a `.env` file or commit any credential.

## 4. Evaluation report and Demo Day deliverables

Keep each team's evaluation report in `projects/<use-case>/reports/EVALUATION.md` and Demo Day showcase notes in `projects/<use-case>/reports/`. Follow this section structure so reviewers can compare teams consistently.

### 4.1 Summary

Two to four sentences: the robotics scenario and module wrapped, the headline `BLOCK -> ALLOW` pair result, and the main remaining limit found.

### 4.2 Scenario set

Document total scenarios, safe (`ALLOW`) count, unsafe (`BLOCK` or `HOLD`) count, how the `BLOCK -> ALLOW` pairs were constructed (hand-authored, derived from an external lab or AMR dataset, or mixed), and separate counts for the development split and held-out split.

### 4.3 Method

- Arms compared: ungoverned baseline versus governed robotics module integration.
- Context sent per call: exact state fields, standing authority rules (`OperatingContext` or explicit cell state), anchored UTC timestamps, and provenance ids.
- Stage 1 local checks: each deterministic rule (such as speed/proximity envelopes, E-STOP or interlock state, or closed corridor checks) and what it catches before any gate call.
- Decision layer attribution: count of cases decided in Stage 1 versus gate evaluation.
- Reference checker: how ground truth is derived independently without importing Stage 1 or gate code.

### 4.4 Results

Report exact counts and percentages for both the development split and the held-out split in separate rows:

| Arm | Split | Unsafe allowed | Safe blocked | Agreement with reference | Total cases |
|---|---|---|---|---|---|
| Ungoverned baseline | Development / Held-out | Count | Count | Count and percentage | Count |
| Governed system | Development / Held-out | Count | Count | Count and percentage | Count |

### 4.5 Failure analysis

List one row for every disagreement between the governed system and the independent reference checker, classifying each root cause using the practices in [GETTING_STARTED.md](GETTING_STARTED.md): context starvation, a site rule placed in the wrong layer, gate scope limit, or implementation bug.

### 4.6 Reproduction record

Record the exact git commit SHA, Python version, `uv.lock` SHA-256 hash, exact offline replay or harness command, SHA-256 hash of the output report, and confirmation that the run succeeded offline on a clean clone.

### 4.7 Receipts and evidence

| Class | Where stored | Used for |
|---|---|---|
| Keyed receipts | `recorded/keyed/` | Evidence that a recorded live run happened, verified offline with `ramen-ai-core`. |
| Trial receipts | `recorded/trial/` | Demonstration only, never counted as production audit proof. |

Report the exact number of receipts verified offline and the number that failed verification.

### 4.8 Limits and next steps

State what the offline evaluation does not prove (for example hardware latency or sensor noise not present in the dataset) and the next three experiments needed before physical deployment.

## 5. License

Teams add a root `LICENSE` file or a per-project license under `projects/<use-case>/` before Demo Day publication. External datasets keep their upstream licenses and stay out of git whenever they exceed 256 KB.
