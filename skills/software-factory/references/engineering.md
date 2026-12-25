# Engineering judgment

Most of a change is decided before the first edit. Someone chooses between two workable designs, decides which component owns a rule, finds the callers the diff never mentions and picks the tests worth keeping. Apply the guidance on this page whatever procedure carries the work, from a one-line fix to full delivery.

For changes to stored data, concurrent writers, replicas or event processing, continue with [evidence for data-system changes](data-systems.md). To show that a decision holds, [verify it locally](local.md).

## Consequential design choices

When two viable approaches satisfy the request but differ in what users experience, what maintainers must support or how costly the choice is to reverse, surface the choice while the caller can still influence it. Keep routine, reversible implementation details in the normal workflow.

Start with the outcome the caller asked for and the constraints that actually bind it, and trace what the system must do to deliver that outcome. Note which claims come from the code, a trace or a measurement, and which rest on assumptions. Where comparable systems or current engineering practice can inform the choice, consult primary sources, link them and explain which conditions carry over.

The coordinating agent investigates first. Walk one real case from the user's starting point through the result and their next action, and inspect the entry points and conventions people already rely on. Describe the outcome in the user's terms, then try two ways to achieve it, including extending the current workflow when it fits. Where would the same person take a different step, see a different result or have to recover differently? Vary a consequential condition, such as returning to unfinished work, to expose assumptions that a successful first use would hide. If the first options share an assumption that could decide the outcome, [generate and compare designs](#generate-and-compare-designs).

Resolve what you can from the request, prior answers and project evidence. Ask about the remaining differences that would most change the experience or be costly to undo, and ground each question in the concrete moment where the designs diverge. For a broad, ambiguous feature, bring the caller three to five questions whose answers would change the design. If only one decision is open, ask just that question. When the caller has already chosen or delegated every material decision, proceed.

Offer two or three credible options per question. For each, say what someone using the feature would experience and what maintainers would need to support. Mark your recommendation, say which priority favors it and what would change your advice, and leave the caller room to propose another answer.

Use the host's interactive question tool when one is available. Group independent questions within the tool's limits, and when one answer could eliminate later questions, ask it first. Accept a single reply such as "use your recommendations except for question two." If the picker is unavailable, fails or the caller says they cannot see it, show the numbered questions, options and recommendations in chat right away. Wait for an answer before doing work that depends on it, and meanwhile continue investigating anything the options share.

Record each choice, who made it and why in the existing brief. Use the agreed outcomes in acceptance checks, compare the final change with them during review and summarize material choices in the PR. If new evidence would change an agreed outcome, explain the finding, reopen that choice with its owner, and update the brief and affected checks. Carry the other answers forward.

Show the person making the choice one caller's path through the proposed design to the result they would see. Draw the handoff, or set the alternatives side by side where the person can read them. Label the decision and the outcome in the terms the code and the caller use, and mark a prediction as such. Use the same labels when you can show what shipped.

For example, a chat user wants to send another message as soon as an answer finishes. A trace showing the stream waiting on an unused sandbox startup justifies testing that a text-only follow-up succeeds while startup is stalled. Both background warmup and startup on first use can pass that test. Warmup can shorten the wait at the first sandbox operation, but it spends capacity on unused starts and needs an owner for work that outlives a turn. Startup on demand avoids that work and puts the latency on the first sandbox operation. How often users need a sandbox and what the wait costs them would change the recommendation. An assertion that a text-only turn starts zero sandboxes selects the on-demand policy. Freeze it only if that policy was chosen.

## Generate and compare designs

Use this pass when the caller asks to explore alternatives or when an open design is costly to get wrong and the obvious options share a consequential assumption. Answer routine questions directly. Keep the caller's constraints and any request for consensus, a prototype or implementation.

1. Write the outcome and constraints in a short brief. Generate approaches from different perspectives before judging them. Ask what the existing system can provide, what an on-call engineer would need to recover, or what would become possible if an assumed requirement were optional. If independent model sessions are authorized and available, give each the same brief and a different perspective in parallel, for example with [`factory consensus design --viewpoint`](consensus.md#choose-the-participants-and-viewpoints). Share their ideas only after each session has returned.
2. Group ideas by how they would work. Compare them against the caller's outcome, constraints and cost of failure. Name the hidden cost or failed requirement behind any appealing idea you drop. Stop generating once the ideas start repeating the same mechanisms.
3. Recommend one design and give the strongest alternative. Explain the uncertainty that could change the recommendation and the first observation that would resolve it. Bring any unresolved caller preference back through [consequential design choices](#consequential-design-choices). When the caller asks for exploration alone, stop at the recommendation and proposed check.

Suppose a webhook sender retries if the receiver takes more than five seconds to apply an event. More workers and faster writes both aim to finish within five seconds. If the sender accepts an acknowledgment before processing finishes, the receiver could store the event and have a worker apply it later. That leaves the risk of applying an event twice. An in-memory set of event IDs loses its records on restart. Before recommending deferred processing, stop a worker just after it applies an event and check what happens when another worker picks up that event.

The idea generation and evaluation steps draw on [Udit Akhouri's ADHD skill](https://github.com/UditAkhourii/adhd/blob/main/skills/adhd/SKILL.md).

## Keep a feature's rules out of shared components

A feature sometimes needs a guarantee from a component that other features share, such as a storage layer, an HTTP client or a request pipeline. Before you build it, decide where each part lives. A parameter, branch or check named for one feature inside a shared component is the warning sign.

Give the shared component a general capability named for what it does, not for the feature, and keep the feature's identity, rules, retries and recovery in the feature's code. When callers that never see the feature must also obey the rule, such as readers of the same files, make it one standing rule in the shared component, because a value that only the feature passes can't reach those callers. Count what unrelated callers pay in database queries, locks and network calls. Skip the work when a caller's input can't be affected, and measure before calling the remaining cost a problem.

For example, an import must keep a copied file hidden from readers until its source record commits. Adding `import_job_id` to the file store's `write` puts the import's claim, retry and clean-up inside storage, and readers still need their own check. Instead, the store accepts an optional hold that only the importing writer passes, and one path rule tells every reader and writer which paths can be held. A rename that can't touch such a path makes no lookup.

## Make implicit state machines explicit

Code often runs a state machine nobody named. Booleans, optional fields and status strings that change together are the warning sign, such as `isLoading`, `error` and `data` on one screen, or `started_at`, `finished_at` and `retry_count` on one job. Each combination is a state, and some combinations should never happen.

List the states the feature actually has and the events that move between them, and check every place that writes one of the values. Find the combinations the code can reach but no state names, such as a failed request that still shows old data, or a job finished twice after a retry. Prefer one value that names the current state, with the data each state needs, and one place that applies transitions. Keep the flags only when every combination is valid.

For example, a sync screen sets `syncing = true` and clears it on success. A failure sets `error` but leaves `syncing` on, so the spinner never stops. An enum with `idle`, `syncing`, `failed(error)` and `synced(date)` makes that combination impossible to write.

## Trace the change beyond the diff

When a design has several writers, find what each one owns. Two independent jobs that record their progress in one file can overwrite each other's updates, and separate progress records may remove the need to coordinate them. When the jobs consume one shared budget, enforce the limit where the budget is updated and exercise competing writes.

When you change a boundary, follow a value to the consumer whose behavior depends on it. A symbol search can miss a shell script that parses stdout, a released client that decodes a field or a cleanup handler that runs after cancellation. Find the assumption that makes the change safe and exercise that consumer. For example, when you add progress output to a command, pipe its output through the existing JSON reader.

When successive fixes fail the same check, find the assumption they share. For a queue that keeps growing after worker increases, measure arrivals and completions per partition. A single busy partition and a slow sink call for different fixes. Choose the next experiment by what would tell the explanations apart.

## Choose which tests to keep

Agents tend to write too many tests and to resist deleting them, so lean the other way. Honor the repository's required checks. Otherwise, a test earns its place only when a credible fault would cause a consequential failure for a caller, the nearest other checks would miss it, and catching it on future changes is worth the setup, runtime and maintenance it costs. A supported older record or a reachable retry can establish that risk before anyone reports an incident. Apply the same standard to every case and assertion the change touches, whoever wrote it and whenever. When one assertion closes the gap, extend an existing case. When recurring coverage adds little, verify the change with a one-time probe.

Use the cheapest boundary that can expose the fault. When the risk lies in wiring, storage, process lifetime or compatibility, drive the real consumer. Control an external dependency with a clock, fake or stub when that preserves the behavior in question. Derive the expected result from the requirement, a trusted example or an invariant. Assert exact error text or payload fields only when callers depend on them. A useful test fails on a plausible wrong result and stays green after an internal refactor. For a disputed assertion, try both edits in a disposable checkout.

Control time, randomness and shared state. Wait for observable events with bounded waits, and give randomized failures replayable inputs. Investigate a flaky failure before accepting a retry. Keep setup small enough that a failure points to the broken promise.

When a check fails, fix the code it caught. Change the check only when the requirement it encodes was wrong or has changed, and say which. Loosening an assertion, skipping or retrying the test, special-casing the test's input in product code and suppressing a diagnostic each hide the fault instead of fixing it. A test that just caught a real fault has earned its place, so don't delete it to get a green run.

Delete tests that do not earn their place, whether the PR added them or the suite already had them: copies of other checks, assertions that only mirror the implementation and cases for requirements that no longer apply. A deletion needs no more justification than that. Tests of published formats, significant side effects and failure paths, including cases where exact bytes matter, usually do earn their place. Judge the suite by the regressions it catches and the cost of keeping it trustworthy. Test counts and coverage percentages alone cannot answer either question.
