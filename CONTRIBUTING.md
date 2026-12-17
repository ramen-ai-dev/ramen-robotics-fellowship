# Contributing

Short rules that keep the repo clean, reproducible, and safe to share.

## Commits and branches

- Use [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`. Write the subject in the imperative and describe what the code now does.
- Work on a feature branch named `feat/<short-neutral-description>`, for example `feat/stage1-period-check`. Use `fix/`, `docs/`, `test/`, or `chore/` for other work. Branch names contain no personal names and no partner names.
- Keep changes small. One logical change per commit.

## Credentials

- Credentials come from the process environment only, for example `RAMEN_API_KEY` exported in your shell or set in your CI secret store.
- No `.env` files. No `python-dotenv` or any other loader that reads one.
- Never commit, print, or log a key. Redact keys from any output you paste into an issue or a chat.
- If a key is ever committed, revoke it in your ramenai.dev account and tell a maintainer before you push again.

## Files

- No committed binary or media file larger than 256 KB. Recordings (`*.webm`, `*.mp4`) stay out of git entirely. Host them elsewhere and link them.
- Check before you push:

  ```bash
  git ls-files -z | xargs -0 wc -c | awk '$1 > 262144 && $2 != "total"'
  ```

  Any output is a file to remove or shrink.
- Fixtures stay small and use `.json`. The `.gitignore` excludes `*.jsonl` and `*.sqlite*` on purpose.

## Tests

- Tests run offline by default, behind the socket guard in `tests/conftest.py` (see "Offline reproducibility" in [GETTING_STARTED.md](GETTING_STARTED.md)).
- Tests that need the network carry `@pytest.mark.live` and skip unless `RAMEN_API_KEY` is set.
- Replay and scoring must pass from a fresh clone with the network off: `uv sync --frozen && uv run pytest -q`.

## Models

- Do not hardcode LLM model version numbers in docs or code. Read the model identifier from configuration or the environment, and write the resolved value into the run output under `out/`.

## Writing style

- In prose, write ramen ai, ramen foundry, and ramen robotics in lowercase with no hyphens. Use hyphens only inside literal package names, repository names, URLs, and CLI flags, such as `ramen-foundry`, `ramen-ai-core`, and `ramen-robotics`.
- No em dashes. Use commas, periods, or parentheses.
- No personal, partner, or candidate names in code, docs, fixtures, or commit messages.
