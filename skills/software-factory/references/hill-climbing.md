# Hill-climbing

Use this workflow to improve a measurable outcome through repeated trials. For a single comparison, use the [baseline guidance](local.md#choose-the-baseline).

1. Define a win. Name the outcome someone experiences, the population, the unit and direction of improvement. Set the smallest gain worth keeping, the guardrails that must stay within bounds (such as correctness or cost per completed task), and the trials, time or spend available. Use the project's own runner. Freeze the metric, workload and guardrails in a [Factory contract](local.md). Reuse checked-in fixtures. Keep generated results and trial notes outside the checkout, and keep confirmation inputs and labels out of the tuning agent's context.
2. Check the measurement. Run the current version on representative cases. Count failures and retries. Check what the denominator leaves out. Compare examples the grader accepts and rejects with the actual outcome. Repeat noisy measurements in comparable conditions. If a label, grader or instrument is wrong, correct it and remeasure the baseline under a new contract. A broken measurement cannot select a winner.
3. Choose one change. Use development cases and traces to find the largest loss you can affect. For latency, trace the path to the user-visible event. Shortening a long step that overlaps other work may save no waiting time. For agent behavior, inspect failed actions and final state. Predict which outcome will move and why. Keep confirmation cases, or a later representative traffic window, separate from the tuning examples.
4. Compare with the best supported version so far. Change one plausible cause and replay matched work. Record the revision, prediction, result, guardrails and decision, including failed trials. Check each candidate while the contract is fixed:

   ```sh
   factory check RUN_ID
   ```

   Carry a gain forward only when it exceeds ordinary variation and keeps the guardrails. When evidence is inconclusive, keep the previous best. Stop at the agreed target or budget, or when the remaining failures suggest no credible next change.
5. Confirm before claiming a win. The incumbent is the last independently supported version, initially the original baseline. Compare the candidate with the incumbent on the same untouched cases or matched field observations. Replace the incumbent only if the candidate beats it by the agreed margin with guardrails intact. When comparable measurements exist, report cumulative progress against the original baseline. If confirmation scores guide another edit or help rank further candidates, reserve fresh evidence for the final claim. Report the user-visible outcome, observed spread and limits. If only a lab proxy improved, record the field measurement still needed and attach it later with [`factory outcome`](local.md#later-outcomes).
