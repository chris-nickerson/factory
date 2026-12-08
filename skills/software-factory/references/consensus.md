# Design and root-cause consensus

Use this workflow when the request or your chosen delivery route calls for two models to agree on a design or diagnosis. Factory reports their agreement, a disagreement that remains, or the capability it needs to proceed. Both participants work read-only. To implement an accepted design, start a separate change workflow within the user's authorization.

The installed skill's `scripts/factory` executable runs these commands. Outside the Factory repository, use it in place of `./factory`.

```sh
./factory consensus design --repo . --task 'Choose the migration order. Preserve old clients and explain the acceptance cases.'
./factory consensus diagnosis --repo . --task 'Identify what causes the duplicate rows. Distinguish a replay from a second request.'
./factory consensus status RUN_ID
./factory consensus resume RUN_ID
```

Give the request the observed facts, requirements, evidence locations and the decision you need. The driver sends the task to both participants and gives each read access to the target checkout, so use this workflow only where sending the task to those harnesses is in scope. The harnesses can inspect sources, but some checks need capabilities outside this workflow. Disclose the missing observation in the decision, or supply a neutral reproduction artifact before starting. Each harness's read and isolation guarantees apply, and the native host determines filesystem isolation. The coordinator keeps the opening reports independent through its delivery order, and its role instructions reinforce that.

For a consequential design, the coordinator first investigates and resolves open caller preferences, following the [design choice guidance](engineering.md#consequential-design-choices). Put the agreed outcomes, constraints, evidence and remaining engineering questions in the neutral task, so both models can test the assumptions independently. Bring their recommendation, the strongest alternative and any unresolved disagreement back to the caller. A confirmed proposal records that the models agree. The caller, or whoever the caller delegated to, chooses which policy enters implementation.

## Role and turn rules

Factory fills participants A and B from different vendors when it can: from two harnesses, or from two vendors' models in Devin. Set either one with `--a SPEC` or `--b SPEC`, such as `--a devin:gpt-6-2-astra --b devin:claude-opus-5-5`. Both use the `standard` model tier by default. For a hard design or a diagnosis with competing explanations, raise both with `--tier frontier`. With one single-vendor harness, both participants use it and the result's `reductions` field says so. `--gpt-model` and `--opus-model` set the model for the participant that uses Codex or Claude Code. See [Roles, harnesses and models](roles.md). Keep each participant's opening session for its later turns, and read the requested and reported model from each call's receipt.

Both participants receive the same neutral task and each writes a fresh, independent opening. The first discussion turn starts only after both openings are saved. B then sees A's opening, and A receives B's opening and response. A model can propose a design, challenge a diagnosis or name evidence that is unavailable.

A takes odd-numbered turns and B even ones. A substantive proposal ends with `STATUS: RESOLUTION_PROPOSED`, and a continuing investigation with `STATUS: OPEN`. To accept a specific proposal, an agent sends exactly two lines:

```text
ACCEPT: turn_NNN_x.md
STATUS: CONFIRMED
```

An amendment is a new proposal. A's final acknowledgment must name the proposal B endorsed. A diagnosis proposal puts `DISPOSITION: CAUSE_IDENTIFIED` or `DISPOSITION: INCONCLUSIVE` on the line above its final status line, and the result reports this disposition separately from agreement.

The default budget is three exchanges and A's final response. Change the budget with `--exchanges` at start. Agents can take as long as they need, so keep the coordinator running while you wait. A malformed reply gets one formatting correction in the same session. Exit 0 means both parties confirmed. Exit 2 means pending, blocked or out of budget.

The JSON report gives the run ID, source digest, artifact directory and participants, and when confirmed, the proposal ID and accepted text. For reasoning, actual session IDs and reported models, read the numbered Markdown turns and each call's receipt. `status` and `resume` compare the source with its original digest. If the workspace has changed, the decision is historical evidence.

Resuming reuses an interrupted call that has a durable successful receipt. If a provider fails, fix the failure and resume on the original source. A run started with a legacy time limit can resume after that limit. A live process in an ambiguous state blocks another dispatch. An unresolved disagreement or a changed subject needs a newly scoped investigation. Keep the earlier run as historical evidence.
