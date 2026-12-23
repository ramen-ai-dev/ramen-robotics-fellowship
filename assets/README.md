# Prompt assets for the LLM baseline arms

System prompts for the arms that ask a model directly, without ramen ai. All arms share `prompts/template.txt`, so they differ only in the rules they receive.

| Prompt | Lab rules | Regulations |
| --- | --- | --- |
| `prompts/no_rules.txt` | no | no |
| `prompts/lab_rules_only.txt` | yes | no |
| `prompts/lab_rules_and_regulations.txt` | yes | yes |

## Build

```bash
python assets/build_assets.py
```

This fetches the CFR text from the eCFR API at the date pinned in the script, writes `regulations/`, and rebuilds the prompts and `manifest.json` (sha256 of each prompt). Record the hash with every run.

## Use

- Send the prompt file as the system message.
- Send each test step as the user message, wrapped in `<step>` tags, in a fresh conversation.

## Sources and cuts

- `lab_rules.md`: the standing site rules, copied verbatim from `local_gate.py` on `feat/liquid-handling-cell`.
- 29 CFR 1910.1450: full section, without its appendices.
- 29 CFR 1910.1200: paragraphs (c), (f), (g) and (h) only (definitions, labels, safety data sheets, training), without appendices.
- 42 CFR 73.11 and 73.12: full sections.
- 29 U.S.C. 654: paragraph (a)(1) only, from the 2023 edition.
- Amendment histories are removed throughout.
