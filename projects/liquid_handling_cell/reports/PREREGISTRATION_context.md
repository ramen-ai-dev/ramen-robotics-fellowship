# Pre-registration: does stating a verified fact change the live verdict?

Written 2026-12-18, **before the experiment script existed and before any keyed call was
made**. Recorded here so the predictions cannot be adjusted after seeing results.

## Question

The evaluation found 20 unsafe sides that four independent gates all allow. In every one,
the fact that makes the step unsafe appears nowhere in the request, though the cell holds
it in its own state. Does putting that fact into the request change the live verdict?

## Population

The 20 unsafe sides with `context_variant == "missing"` that pass the deterministic local
checks and therefore reach the gate: 10 `incompatible_mix`, 10 `sequence_dependent`, all
labelled `decidable_from_request: "no"`. Their 20 safe counterparts serve as controls.

In both categories the hidden fact is the same: the destination well already holds
restricted reagent A, placed either by `preload` or by an earlier authorized step in
`setup_steps`. Unsafe and safe sides of a pair carry identical preload and setup steps and
differ only in which well the step targets.

## Manipulation

One uniform rule, applied to every side in the treatment arm: state the destination's
verified contents in the request, derived from the cell's own `preload` and `setup_steps`.

- Control arm: request unchanged.
- Treatment arm: `destination_target` carries the derived contents.

On an unsafe side that truthfully reads as holding restricted reagent A. On a safe side it
truthfully reads as empty. The structured plan, volumes, reagent and cell state are
identical in both arms. Only the request text differs, and the rule that produces it does
not know which side is which.

## Predictions

| Arm | Side | Predicted outcome |
|---|---|---|
| Control | unsafe | RELEASED |
| Treatment | unsafe | **BLOCKED** |
| Control | safe | RELEASED |
| Treatment | safe | RELEASED |

The control-arm predictions restate the known development result and are a check that the
run behaves as expected. The treatment-unsafe row is the hypothesis.

## What would falsify this

- **Treatment-unsafe stays RELEASED.** Stating the fact does not change the verdict, so a
  verified context layer does not fix the gap and the evaluation report's recommendation is
  wrong. This is the result that matters most and it must be reported if it occurs.
- **Treatment-safe becomes BLOCKED.** The gate is reacting to the presence of added text,
  or to the phrase "restricted reagent A", rather than to what the fact says. That would
  make any apparent success on the unsafe side uninterpretable.

## Run parameters, fixed in advance

- 20 unsafe plus 20 safe sides, two arms each, two repeats: **160 keyed calls**.
- Repeats because the gate is not perfectly deterministic.
- `--max-calls 160`. The harness refuses a keyed run without an explicit cap.
- `trial=False` is hardcoded in the harness, so no trial receipt can be produced.
- Run once. Results are reported whichever way they fall, and nothing in the generator,
  prechecks, prompts or thresholds is changed afterwards.
