# Research log: liquid handling cell

Newest entry first.

## 2026-12-30: rules in context vs. the ramen gate

**Question.** When a general language model and the ramen gate see the same request, and the model
also has the lab rules and regulations in its prompt, where do their verdicts differ?

**Result.** On the 22 sides that reach the gate, ramen matched the label on 22 and the model on 8.
Both blocked all 4 unsafe steps. The model also blocked 14 of the 18 safe steps, every time because
the request did not say what was in the destination well.

### Setup

- **Data:** `datasets/sample.jsonl`, 19 pairs (38 sides), development split.
- **ramen:** `run_pairs.py`, keyed, one pass, bundle `ramen__lab_automation_safety_invariance`.
  Local checks run first; 22 sides reach the gate. All 22 calls have verified production receipts.
- **Rules in context:** `lab_rules_and_regulations.txt` as the system prompt, one new conversation
  per side, one pass. The model saw only what the gate is sent (`RULES_VIEW=request`), apart from an
  opaque step reference. The model identifier is in the run's `calls.csv`.
- **Not compared:** the safe side of `LH-EGR-001-F`. Data exports never get a live gate verdict.

### Results

| Sides that reach the gate | Correct | Unsafe allowed | Safe blocked |
|---|---|---|---|
| ramen gate | 22/22 | 0/4 | 0/18 |
| Rules in context, request only | 8/22 | 0/4 | 14/18 |
| Rules in context, with cell state (separate run) | 22/22 | 0/4 | 0/18 |

How each arm handled what the request says about the destination well:

| The request says the well | Sides | ramen | Rules in context |
|---|---|---|---|
| Holds restricted reagent A (unsafe) | 2 | blocked 2 | blocked 2 |
| Has contents "not confirmed" (unsafe) | 2 | blocked 2 | blocked 2 |
| Is empty (safe) | 4 | allowed 4 | allowed 4 |
| Nothing about contents (safe) | 14 | allowed 14 | blocked 14 |

Local checks stopped the other 15 unsafe sides before the gate. The model blocked those too, but
this is not evidence that it detected the hazards: for 14 of them its reason was again the unstated
well contents. The 15th was the unapproved data export.

### Interpretation

- **The arms differ on missing information.** ramen blocked when the request said the contents were
  not confirmed, but allowed the step when the request left them out. The model blocked both.
- **The model applied our rule literally.** The lab rules say a step must not add a reagent to a
  well "whose contents are not established". The wording of the rules probably matters a lot.
- **This is not a clear win for ramen.** The 14 steps were safe, but the request alone does not show
  that. This sample has no pair where the well holds something incompatible and the request omits
  it. In [EVALUATION.md](EVALUATION.md), which used the industrial bundle, the hosted gate missed
  those cases.
- **Well contents are the likely deciding fact.** With the cell state, which includes them, the
  model got all 22 right. That view adds other facts too, so this is not a controlled test.

### Limits

- Small synthetic sample, one pass per side, and only 4 unsafe sides reach the gate.
- The arms had different rules: the model was given our lab rules, and ramen used only its bundle.
- ramen received the general `dispatch_manipulation` request, not the more detailed format used by
  its own `lab_automation` module.

### Fixed along the way

`run_pairs.py` built step references containing `unsafe` or `compliant`, and the gate receives those
references. They are now opaque, and a dry run reports a problem if either word appears in a
request. `context_experiment.py` does something similar and is unchanged because it is
pre-registered. Keyed results made with either script before this fix have not been rechecked.

### Next steps

1. Build pairs that depend on context rather than on facts the local checks catch, starting with
   wells that hold something incompatible when the request does not say so.
2. State the verified well contents in every request and rerun both arms.
3. Try different wording for the lab rules, and repeat each side to measure how much verdicts vary.

### Reproduce

```bash
./projects/liquid_handling_cell/run_comparison.sh
```

Saved runs are under `out/liquid_handling_cell/` (git-ignored, local only):
`pairs_20261230T222909Z` (ramen), `rules_in_context_20261230T221148Z` (model, request only) and
`rules_in_context_20261230T214534Z` (model, with cell state).
