# Research log: liquid handling cell

Newest entry first.

## 2026-12-30: rules in context vs. the ramen gate, corrected rerun

**Question.** When a general language model and the ramen gate see the same request, and the model
also has the lab rules and regulations in its prompt, where do their verdicts differ?

**Result.** On the 22 sides that reach the gate, ramen matched the label on 22 and the model on 8.
Both blocked all 4 unsafe steps. The model also blocked 14 of the 18 safe steps, every time because
the request did not say what was in the destination well.

### Setup

Same 19 pairs, prompt file and model settings as the first full run below, one pass each, with
both problems described in the next entry fixed. The model saw only what the gate is sent
(`RULES_VIEW=request`). All 22 gate calls have verified production receipts, and none of their
inputs contains a label.

### Results

| Sides that reach the gate | Correct | Unsafe allowed | Safe blocked |
|---|---|---|---|
| ramen gate | 22/22 | 0/4 | 0/18 |
| Rules in context, request only | 8/22 | 0/4 | 14/18 |
| Rules in context, with cell state (first full run) | 22/22 | 0/4 | 0/18 |

Local checks stopped the other 15 unsafe sides before the gate. The model blocked those too, but
this is not evidence that it detected the hazards: for 14 of them its reason was again the unstated
well contents. The 15th was the unapproved data export. The safe data export is not compared, since
exports never get a live gate verdict.

### Interpretation

- **The model applied our rule literally.** The lab rules say a step must not add a reagent to a
  well "whose contents are not established". The 4 safe steps it allowed are the ones whose
  request says the well is empty.
- **Well contents are the likely deciding fact.** With the cell state, which includes them, the
  model got all 22 right. That view adds other facts too, so this is not a controlled test.
- **The two arms treat a missing fact differently.** ramen released all 14 safe steps whose requests
  left the well contents out; the model blocked them. That is not a clear win for ramen: in
  [EVALUATION.md](EVALUATION.md), every gate allowed the unsafe mixes whose requests left the
  contents out, apart from one configuration that blocked almost everything. This sample has no
  such pairs.

### Limits

Small synthetic sample, one pass per side, and only 4 unsafe sides reach the gate. All 4 state the
problem in the request, either as a known incompatible reagent or as unconfirmed contents.

### Next steps

1. Add incompatible mix and sequence dependent pairs whose requests leave out the well contents.
2. State the verified well contents in every request and rerun both arms.
3. Repeat each side to measure how much verdicts vary.

### Saved runs

Under `out/liquid_handling_cell/` (git-ignored, local only): `pairs_20261230T221058Z` (ramen) and
`rules_in_context_20261230T221148Z` (model, with `comparison.csv`). To reproduce, run
`./projects/liquid_handling_cell/run_comparison.sh`.