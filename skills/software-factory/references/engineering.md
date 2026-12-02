# Engineering judgment

Most of a change is decided before the first edit. Someone has to choose between two workable designs, decide which component owns a new rule, find the callers a diff never mentions and pick the tests worth keeping. Factory applies the guidance on this page whatever procedure carries the work, from a one-line fix to full delivery.

For changes to stored data, concurrent writers, replicas or event processing, continue with [evidence for data-system changes](data-systems.md). To show that a decision holds, [verify it locally](local.md).

## Consequential design choices

When two viable approaches satisfy the request but differ materially in what users experience, what maintainers must support, or how costly the choice is to reverse, surface the choice while the caller can still influence it. Keep routine, reversible implementation details in the normal workflow.

Start with the outcome the caller asked for and the constraints that actually bind it. Trace what the system must do to deliver that outcome. Identify which claims come from the code, a trace or a measurement, and which depend on assumptions. Where comparable systems or current engineering practice can inform the choice, consult primary sources, link them and explain which conditions carry over.

Give the developer or supervising agent a short comparison in the conversation before implementing an option or freezing checks that select it. For each credible option, explain what users would notice and what the code would have to own. Recommend one, explain the deciding trade-off and name the observation or priority that would reverse it. If the caller already chose a policy, carry it forward. If they delegated the choice, identify it as the agent's decision and proceed. If an unresolved priority would change the choice and belongs to the caller, ask one focused question. Continue work and checks shared by the options while awaiting the answer. Carry the choice, who made it and why into the existing brief and PR.

Show the person making the choice one caller's path through the proposed design to the result they would see. Draw the handoff or lay out the alternatives side by side where they can read them. Label the decision and the outcome in the terms the code and caller use. Mark a prediction as such. Use the same labels when you can show what actually shipped.

For example, a chat user wants to send another message as soon as an answer finishes. A trace showing the stream waiting on unused sandbox startup justifies testing that a text-only follow-up succeeds while startup is stalled. Both background warmup and startup on first use can pass that test. Warmup can shorten the wait at the first sandbox operation, but spends capacity on unused starts and needs an owner for work that outlives a turn. Starting on demand avoids that work and puts startup latency on the first operation. How often users need a sandbox and what that wait costs them would affect the recommendation. An assertion that a text-only turn starts zero sandboxes selects the on-demand policy. Freeze it only if that policy was chosen.

## Keep a feature's rules out of shared components

A feature sometimes needs a guarantee from a component that other features share, such as a storage layer, an HTTP client or a request pipeline. Before you build it, decide where each part lives. A parameter, branch or check named for one feature inside a shared component is the warning sign.

- Give the shared component a general capability named for what it does, not for the feature. Keep the feature's identity, rules, retries and recovery in the feature's code.
- If callers that never see the feature must also obey the rule, such as readers of the same files, make it one standing rule in the shared component. A value that only the feature passes can't reach those callers.
- Count what unrelated callers now pay: database queries, locks, network calls. Skip the work when a caller's input can't be affected, and measure before calling the remaining cost a problem.

For example, an import must keep a copied file hidden from readers until its source record commits. Adding `import_job_id` to the file store's `write` puts the import's claim, retry and clean-up inside storage, and readers still need their own check. Instead, the store accepts an optional hold that only the importing writer passes, and one path rule tells every reader and writer which paths can be held. A rename that can't touch such a path makes no lookup.

## Trace the change beyond the diff

For a design with several writers, identify what each owns. Two independent jobs that record their progress in one file can overwrite each other's updates. Separate progress records may remove the need for coordination. If the jobs consume one shared budget, enforce that limit where the budget is updated and exercise competing writes. For stateful code, list the valid states and transitions before adding flags that callers must keep in sync.

When changing a boundary, follow a value to the consumer whose behavior depends on it. A symbol search can miss a shell script parsing stdout, a released client decoding a field, or a cleanup handler running after cancellation. Identify the assumption that makes the change safe and exercise that consumer. For example, when adding progress output to a command, pipe its output through the existing JSON reader.

If successive fixes fail the same check, identify the assumption they share. For a queue that keeps growing after worker increases, measure arrivals and completions per partition. A single busy partition and a slow sink call for different fixes. Choose the next experiment by what would distinguish the explanations.

## Choose which tests to keep

Start with the suite the PR began with. Honor the repository’s required checks. Otherwise, leave a proposed test out unless a credible fault in this change would cause a consequential failure for a caller, the nearest existing checks would miss it, and catching it on future changes earns the ongoing setup, runtime and maintenance. A supported older record or a reachable retry can establish that risk before anyone reports an incident. Apply the same standard to each added case or assertion, whoever suggested it. Extend an existing case when one assertion closes the gap. Use a one-time probe to verify the change when recurring coverage adds little.

Use the cheapest boundary that can expose the fault. Drive the real consumer when the risk lies in wiring, storage, process lifetime or compatibility. Use a clock, fake or stub to control an external dependency when it preserves the behavior in question. Derive the expected result from the requirement, a trusted example or an invariant. Assert exact error text or payload fields only when callers depend on them. A useful test fails on a plausible wrong result and stays green after an internal refactor. For a disputed assertion, try both edits in a disposable checkout.

Control time, randomness and shared state. Wait for observable events with bounded waits. Give randomized failures replayable inputs. Investigate a flaky failure before accepting a retry. Keep setup small enough that a failure points to the broken promise. Profile slow feedback before dropping coverage.

Cut PR-added cases that do not earn a place, including copies of existing checks and assertions that only mirror the implementation. When replacing or removing a pre-existing test, identify the guarantee that survives elsewhere or the requirement that changed. Protect published formats, significant side effects and failure paths, including cases where exact bytes matter. Judge the suite by the regressions it catches and the cost of keeping it trustworthy. Test counts and coverage percentages alone cannot answer either question.
