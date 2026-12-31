# ramen vs. policies in context: the web page

Enter one lab step, click Run, and compare two verdicts side by side:

- **ramen ai** judges it with its lab automation bundle.
- **Policies in context** is a Claude model with our lab rules and regulations in its prompt.

## Run it

You need [uv](https://docs.astral.sh/uv/), a ramen ai key ([ramenai.dev](https://ramenai.dev)) and an Anthropic key ([platform.claude.com](https://platform.claude.com)).

1. Open a terminal in the root of this repository.
2. Set your own keys. They last until you close the terminal. Do not put them in a file in this repo.

   ```bash
   export RAMEN_API_KEY="your-ramen-key"
   export ANTHROPIC_API_KEY="your-anthropic-key"
   ```

3. Start the server. The first time takes longer, because it downloads the packages.

   ```bash
   uv run --frozen --group sim --group llm python projects/liquid_handling_cell/frontend/portal.py
   ```

4. Open <http://127.0.0.1:8765>. Keep the terminal open while you use the page. Ctrl+C stops the server.

Opening `portal.html` directly does not work: the page needs the server.

## Use it

Every Run makes live calls on your keys. The Claude calls are paid.

| Tab | What you enter | Live calls |
| --- | --- | --- |
| Prompt | Free text, sent unchanged to both | 2 |
| Test | An unsafe and a safe version of one step. Pick a sample or fill in the form. "Edit as JSON" shows the same test as JSON | up to 4 |

In a test, both are sent only the fields under "Sent to both". "Cell state" is seen only by the local checks, which run before ramen. If they stop a step, ramen is not asked.

The settings panel shows the model, the policies and the full system prompt. They cannot be changed on the page. To change them, set these before starting the server:

| Variable | Meaning | Default |
| --- | --- | --- |
| `RULES_MODEL` | Claude model ID | `DEFAULT_MODEL` in `../harness/context_judge.py` |
| `RULES_PROMPT` | A file in `assets/prompts/` | `lab_rules_and_regulations.txt` |

Results are saved in `out/liquid_handling_cell/portal/`, which git ignores.

## If something goes wrong

| You see | Do this |
| --- | --- |
| `ERR_CONNECTION_REFUSED` | The server is not running. Do step 3 |
| "Not set: RAMEN_API_KEY" (or the Anthropic key) | Stop the server, do step 2 in the same terminal, start it again |
| "Address already in use" | A server is already running, so open the page. Or add `--port 8766` to the command and open that port |

## Files

| File | Purpose |
| --- | --- |
| `portal.py` | The local server. Calls ramen and Claude |
| `portal.html` | The page |
| `../harness/context_judge.py` | The Claude call, shared with `tests/test_rules_in_context.py` |
| `../harness/run_pairs.py` | Runs a test through the local checks and ramen |
| `tests/test_portal.py` | Offline checks, from the repo root: `uv run --frozen --group llm pytest tests/test_portal.py` |
