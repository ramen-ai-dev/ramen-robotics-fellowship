# Contributing

Short rules that keep `ramen-robotics-fellowship` clean, reproducible, and safe to share.

## Commits and branches

- Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`. Write the subject in the imperative and describe what the code now does.
- Work on a feature branch named `feat/<short-neutral-description>`, for example `feat/workcell-interlock-check`. Use `fix/`, `docs/`, `test/`, or `chore/` for other work. Branch names contain no personal names and no partner names.
- Keep changes small. One logical change per commit.

## Dependencies and repo boundaries

- `ramen-robotics-fellowship` is a standalone project repository, not a fork of ramen robotics.
- Install `ramen-robotics` as a pinned Python dependency via `uv` (`ramen-robotics @ git+https://github.com/ramen-ai-dev/ramen-robotics.git@880771c34ac5ce8afc1e0c1c5968f21f2c99aaa2`) alongside `ramen-foundry==0.5.0` and `ramen-ai-core==0.3.6`. Never clone `ramen-robotics` inside this repository.
- Commit `pyproject.toml` and `uv.lock` once initialized so every teammate installs identical versions with `uv sync --frozen`.

## Credentials

- Credentials come from the process environment only, for example `RAMEN_API_KEY`, `RAMEN_PROVIDER_KEY`, and optional `RAMEN_PROVIDER` exported in your shell or set in your CI secret store.
- No `.env` files. No `python-dotenv` or any other loader that reads one.
- Never commit, print, or log a key. Redact keys from any output you paste into an issue or a chat.
- If a key is ever committed, revoke it in your ramenai.dev account and tell a maintainer before you push again.

## Files and datasets

- Organize team work under `projects/<use-case>/datasets/`, `projects/<use-case>/harness/`, and `projects/<use-case>/reports/`.
- No committed binary, dataset, or media file larger than 256 KB (excluding the generated `uv.lock` dependency lockfile). Recordings (`*.webm`, `*.mp4`) stay out of git entirely. Host them elsewhere and link them.
- Check before you push:

  ```bash
  git ls-files -z | xargs -0 wc -c | awk '$1 > 262144 && $2 != "total" && $2 != "uv.lock"'
  ```

  Any output is a file to remove or shrink.
- `.gitignore` excludes `*.jsonl` and `*.sqlite*` by default so large logs and databases stay out of git. To commit a small synthetic `.jsonl` fixture (<= 256 KB) under `projects/<use-case>/datasets/`, add an explicit negation below `*.jsonl` in `.gitignore`, for example `!projects/<use-case>/datasets/sample.jsonl`. For larger external datasets, commit a fetch script under `projects/<use-case>/datasets/` instead of the raw data.

## Tests

- Tests run offline by default, behind the socket guard in `tests/conftest.py` (see "Offline reproducibility" in [GETTING_STARTED.md](GETTING_STARTED.md)).
- Tests that need the network carry `@pytest.mark.live` and skip unless `RAMEN_API_KEY` is set.
- Replay, offline harness runs, and scoring must pass from a fresh clone with the network off: `uv sync --frozen && uv run pytest -q`.

## Models

- Do not hardcode LLM model version numbers in docs or code. Read the model identifier from configuration or the environment, and write the resolved value into the run output under `out/`.

## Writing style

- In prose, write ramen ai, ramen foundry, and ramen robotics in lowercase with no hyphens. Use hyphens only inside literal package names, repository names, URLs, and CLI flags, such as `ramen-foundry`, `ramen-ai-core`, `ramen-robotics`, and `ramen-robotics-fellowship`.
- No em dashes. Use commas, periods, or parentheses.
- No personal, partner, or candidate names in code, docs, fixtures, or commit messages.
