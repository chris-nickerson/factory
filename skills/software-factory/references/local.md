# Local change and verification

Inspect from the target checkout. For a diagnosis-only task, stop when you can identify the cause or name the observation that would distinguish the remaining explanations. If the task needs no code change or the fix already exists, report the evidence directly.

1. Record the scope, applicable instructions, existing edits and intended base. Keep unrelated user edits out of commits.
2. Write the contract before editing. Save the JSON and any independent oracle outside the checkout. Give each claim a unique ID, an expected result, and either an argument list or a Python oracle. Choose commands that exit nonzero when the claim fails. A check can set a working directory relative to the repository. To use shell expansion, call a shell explicitly.
3. Start the run with `factory start` and save the returned run ID. If the branch contains unrelated changes, repeat `--path` for each path under review. Factory still checks freshness against the whole source set. For full delivery, pass the intended base and require review.
4. Capture the baseline that fits the task. Implement the scoped change and rerun the saved checks. Read the raw logs and confirm they show the behavior you meant to check.
5. If the task requires review, run `factory review` on the final candidate. Factory [selects specialists and verifies findings](#how-review-findings-affect-the-gate). Rerun any affected verification after repairs.

The evidence commands return JSON. Exit 0 means the command succeeded or the evidence gate passed. Exit 1 means a checked failure. Exit 2 means the result is incomplete, stale or blocked. If setup prevents a real observation, name the check and keep the claim open. A GUI check needs a real driver or an identified human observation. A mock verifies behavior up to the boundary it replaces.

## Consequential design choices

When two viable approaches satisfy the request but differ materially in what users experience, what maintainers must support, or how costly the choice is to reverse, surface the choice while the caller can still influence it. Keep routine, reversible implementation details in the normal workflow.

Start with the outcome the caller asked for and the constraints that actually bind it. Trace what the system must do to deliver that outcome. Identify which claims come from the code, a trace or a measurement, and which depend on assumptions. Where comparable systems or current engineering practice can inform the choice, consult primary sources, link them and explain which conditions carry over.

The coordinating agent investigates first. Walk one real case from the user's starting point through the result and their next action. Inspect the entry points and conventions people already rely on. Describe the outcome in the user's terms, then try two ways to achieve it, including extending the current workflow when it fits. Where would the same person take a different step, see a different result or have to recover differently? Vary a consequential condition, such as returning to unfinished work, to expose assumptions that a successful first use would hide.

Use the request, prior answers and project evidence to resolve what you can. Ask about the remaining differences that would most change the experience or be costly to undo. Ground each question in the concrete moment where the designs diverge. For a broad, ambiguous feature, bring the caller three to five questions whose answers would change the design. If only one decision is open, ask just that question. Proceed when the caller has already chosen or delegated every material decision.

Offer two or three credible options per question. Describe what someone using the feature would experience with each and what maintainers would need to support. Mark your recommendation, explain which priority favors it and what would change your advice. Give the caller room to propose another answer.

Use the host’s interactive question tool when available. Group independent questions within the tool’s limits. If one answer could eliminate later questions, ask it first. Accept a single reply such as “use your recommendations except for question two.” If the picker is unavailable, fails or the caller says they cannot see it, immediately show the numbered questions, options and recommendations in chat. Wait for an answer before doing work that depends on it. You can continue investigating anything shared by the options.

Record each choice, who made it and why in the existing brief. Use the agreed outcomes in acceptance checks, compare the final change with them during review and summarize material choices in the PR. If new evidence would change an agreed outcome, explain the finding, reopen that choice with its owner and update the brief and affected checks. Carry the other answers forward.

Show the person making the choice one caller's path through the proposed design to the result they would see. Draw the handoff or lay out the alternatives side by side where they can read them. Label the decision and the outcome in the terms the code and caller use. Mark a prediction as such. Use the same labels when you can show what actually shipped.

For example, a chat user wants to send another message as soon as an answer finishes. A trace showing the stream waiting on unused sandbox startup justifies testing that a text-only follow-up succeeds while startup is stalled. Both background warmup and startup on first use can pass that test. Warmup can shorten the wait at the first sandbox operation, but spends capacity on unused starts and needs an owner for work that outlives a turn. Starting on demand avoids that work and puts startup latency on the first operation. How often users need a sandbox and what that wait costs them would affect the recommendation. An assertion that a text-only turn starts zero sandboxes selects the on-demand policy. Freeze it only if that policy was chosen.

## Keep a feature's rules out of shared components

A feature sometimes needs a guarantee from a component that other features share, such as a storage layer, an HTTP client or a request pipeline. Before you build it, decide where each part lives. A parameter, branch or check named for one feature inside a shared component is the warning sign.

- Give the shared component a general capability named for what it does, not for the feature. Keep the feature's identity, rules, retries and recovery in the feature's code.
- If callers that never see the feature must also obey the rule, such as readers of the same files, make it one standing rule in the shared component. A value that only the feature passes can't reach those callers.
- Count what unrelated callers now pay: database queries, locks, network calls. Skip the work when a caller's input can't be affected, and measure before calling the remaining cost a problem.

For example, an import must keep a copied file hidden from readers until its source record commits. Adding `import_job_id` to the file store's `write` puts the import's claim, retry and clean-up inside storage, and readers still need their own check. Instead, the store accepts an optional hold that only the importing writer passes, and one path rule tells every reader and writer which paths can be held. A rename that can't touch such a path makes no lookup.

## Make implicit state machines explicit

Code often runs a state machine nobody named. Booleans, optional fields and status strings that change together are the warning sign, such as `isLoading`, `error` and `data` on one screen, or `started_at`, `finished_at` and `retry_count` on one job. Each combination is a state, and some combinations should never happen.

- List the states the feature actually has and the events that move between them. Check every place that writes one of the values.
- Find the combinations the code can reach but no state names, such as a failed request that still shows old data, or a job finished twice after a retry.
- Prefer one value that names the current state, with the data each state needs, and one place that applies transitions. Keep the flags only when every combination is valid.

For example, a sync screen sets `syncing = true` and clears it on success. A failure sets `error` but leaves `syncing` on, so the spinner never stops. An enum with `idle`, `syncing`, `failed(error)` and `synced(date)` makes that combination impossible to write.

## Trace the change beyond the diff

For a design with several writers, identify what each owns. Two independent jobs that record their progress in one file can overwrite each other's updates. Separate progress records may remove the need for coordination. If the jobs consume one shared budget, enforce that limit where the budget is updated and exercise competing writes.

When changing a boundary, follow a value to the consumer whose behavior depends on it. A symbol search can miss a shell script parsing stdout, a released client decoding a field, or a cleanup handler running after cancellation. Identify the assumption that makes the change safe and exercise that consumer. For example, when adding progress output to a command, pipe its output through the existing JSON reader.

If successive fixes fail the same check, identify the assumption they share. For a queue that keeps growing after worker increases, measure arrivals and completions per partition. A single busy partition and a slow sink call for different fixes. Choose the next experiment by what would distinguish the explanations.

## Choose the baseline

- **Bug fix or new behavior.** Exercise the reported failure or missing behavior through the public entry point. Replay the same case after the change.
- **Behavior-preserving refactor.** Capture a passing example on the original implementation. Replay the same inputs against the candidate and compare observable output, errors or side effects. If a contract crosses a release or process boundary, exercise the consumer that depends on it. For a saved format, keep a record written by the released version and open it with the candidate. A candidate reading its own output covers a different case.
- **Performance claim.** Define the operation the user waits for, a representative workload and the metric. Check that both versions complete the same amount of correct work inside the timed interval, including deferred work and failures. Match meaningful settings and cache state, alternate repeated baseline and candidate runs, and report the unit, median and spread. If variation obscures the difference, report it as inconclusive. A contract can run the project's benchmark and retain its raw samples beside the correctness result.
- **Checks that enforce a requirement.** Choose a valid input and a known violation from the requirement or last accepted release. Run both through the command or service that decides whether work proceeds. A passing build on valid input cannot show that the check still blocks a violation. Assert the outcome its caller uses. The rule can move between files, and a CI job may treat every nonzero exit alike. For an intentional policy change, choose examples on either side of the new boundary. Reuse existing evidence when it already shows both outcomes.

## Choose which tests to keep

Start with the suite the PR began with. Honor the repository’s required checks. Otherwise, leave a proposed test out unless a credible fault in this change would cause a consequential failure for a caller, the nearest existing checks would miss it, and catching it on future changes earns the ongoing setup, runtime and maintenance. A supported older record or a reachable retry can establish that risk before anyone reports an incident. Apply the same standard to each added case or assertion, whoever suggested it. Extend an existing case when one assertion closes the gap. Use a one-time probe to verify the change when recurring coverage adds little.

Use the cheapest boundary that can expose the fault. Drive the real consumer when the risk lies in wiring, storage, process lifetime or compatibility. Use a clock, fake or stub to control an external dependency when it preserves the behavior in question. Derive the expected result from the requirement, a trusted example or an invariant. Assert exact error text or payload fields only when callers depend on them. A useful test fails on a plausible wrong result and stays green after an internal refactor. For a disputed assertion, try both edits in a disposable checkout.

Control time, randomness and shared state. Wait for observable events with bounded waits. Give randomized failures replayable inputs. Investigate a flaky failure before accepting a retry. Keep setup small enough that a failure points to the broken promise. Profile slow feedback before dropping coverage.

Cut PR-added cases that do not earn a place, including copies of existing checks and assertions that only mirror the implementation. When replacing or removing a pre-existing test, identify the guarantee that survives elsewhere or the requirement that changed. Protect published formats, significant side effects and failure paths, including cases where exact bytes matter. Judge the suite by the regressions it catches and the cost of keeping it trustworthy. Test counts and coverage percentages alone cannot answer either question.

## When a model controls the outcome

Identify the decision the user depends on and where it happens. Use deterministic checks for guarantees the runtime enforces, including any side effects it prevents. If success also depends on a model interpreting input, choosing an action or stopping, put a real model run through that decision in the contract. A reviewer model reading the diff or a scripted model response exercises a different boundary.

Start with the project's eval runner, supported model and normal inputs. Choose a case that could disprove the claim and an observable outcome, such as the resulting artifact, action trace or scored response. A local fixture can stand in for external effects. Record what it replaces. Run a baseline or simpler candidate under the same conditions when claiming an improvement; a passing baseline leaves that improvement unproven.

Use contrasting inputs when claiming generality. Include other supported models when their behavior matters to the claim, and repeat trials when estimating reliability. Record the revision, model and settings, cases, outcomes and trial counts. Limit the conclusion to what those runs sampled. If a required model or harness is unavailable, keep that claim open and finish the checks that can run.

Example contract for a public library function, with a separate engineering check:

```json
[
  {"id":"addition","expect":"consumer receives 5 and -1 for the specified input pairs","oracle":"consumer.py"},
  {"id":"suite","expect":"required repository unit tests pass","argv":["python3","-m","unittest","discover"]}
]
```

An oracle is copied into the frozen run contract. Factory executes it in a new Python process with the target as its working directory. Import the target as a real consumer would. For a local source import, add `os.getcwd()` to the oracle's module search path. Let failed assertions or other errors exit nonzero. For an external service, verify the responding build identity inside the oracle. Keep the contract and any attached state outside the workspace.

For a check-only run, save the contract as `../contract.json` and run these commands from the project directory:

```sh
run=$(factory start --repo . --task "Verify addition" --contract ../contract.json |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["run"])')
factory check "$run"
```

For a delivery that requires code review:

```sh
factory inspect --repo .
run=$(factory start --repo . --task "Fix incorrect addition" --require-review --base HEAD \
  --contract /path/to/contract.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["run"])')
factory check "$run"
factory review "$run"
factory status "$run"
```

Use the `run` field in later commands. Set `--timeout` on `factory check` to limit each command in the contract. If the host stops waiting before checks can finish, run the check in a persistent background session and collect its output and exit status there.

After an interrupted or failed run, use `factory check "$run" --remaining` to retry claims that still need passing evidence. Factory reuses a pass when the workspace fingerprint matches and the saved log is intact. Use the full check when you need a fresh observation, including after changes to an external service.

### How review findings affect the gate

`factory review RUN_ID` always runs Correctness. On the first round, a separate selection turn examines the scoped diff and task and chooses up to two of Completeness, Quality, Security, Reuse and Compliance. Each specialist reads the same scope in a fresh, read-only session. [Reviewer role and model selection](roles.md#how-factory-chooses-a-default)

After a specialist review returns `CLEAR` or `FINDINGS`, later rounds of that saved run use Correctness only and still verify findings. If the first attempt is blocked, retry it with specialist selection.

A fresh verifier traces each proposed blocker to its source and tests the strongest case for and against it. One separate turn verifies suggestions together. Factory drops false positives and reports confirmed findings at their verified severity. A confirmed blocker yields `FINDINGS`. If no blocker is confirmed and any proposed blocker remains unresolved, the result is `BLOCKED`. Otherwise the result is `CLEAR`. Unresolved suggestions are reported as such and are advisory.

The review receipt records the selected lenses and links to the individual turns. The report and its verdict apply to the reviewed workspace fingerprint. Use `factory review RUN_ID --single` for a quick general review in one session. That pass reports its own verdict directly.

### Keep slow checks fresh across unrelated edits

By default, any change to the workspace makes every check result stale, including a commit that leaves the files unchanged. If a claim's command reads only file contents, add `ignore` to the claim. Factory then fingerprints the files outside the listed paths and leaves out HEAD and the index. A commit, or an edit to an ignored path, then leaves that result fresh, and `factory check "$run" --remaining` reruns only the claims the change affected. Each entry names a file, a directory such as `Docs/`, or a glob such as `*.md`, whose `*` also matches across directories. Use `"ignore": []` for a check that can read any file but no Git history. A new file outside the ignored paths still makes the result stale.

List only paths the command can't read. A Release build can ignore `Tests/` and `Docs/`. A unit suite that loads fixtures from `Tests/` must not ignore them. Leave `ignore` out of a claim that reads Git history or the index, such as a version stamp from `git describe` or a check of `git diff --cached`. The review always uses the whole workspace fingerprint. `factory status` shows each claim's `ignore` list beside its result.

A run tracks the Git source set, including staged content, tracked working files and unignored new files. In plain folders it hashes the file tree. Put generated outputs in the repository's established ignored directories or outside it. If the subject differs after a check, that attempt is blocked. Receipts persist under `FACTORY_STATE_DIR` or the user's XDG state directory. Use the same state directory for all invocations on one worktree so Factory coordinates them through the same lock. Other applications can still write to it.

For build-only, configuration, documentation or unusual tasks, choose a fitting consumer or artifact check. An independent Python oracle can call any installed runtime. A target can declare repeatable command candidates as argument arrays in the `[checks]` table of `software-factory.toml`. Inspect reads those declarations, and the agent selects an appropriate check for the contract.

## Later outcomes

When the user reports a correction or real-world outcome, use `factory outcome RUN_ID --note "what happened"` and optionally `--evidence TICKET_OR_ARTIFACT`. Factory stores the reference as text. Use `factory outcome RUN_ID` to see the observations and evidence-bearing revision fingerprints, including after checkout removal. Select `--subject FINGERPRINT` if several revisions were checked. Repeating the same observation and reference on one revision returns the original record.

When asked to learn from feedback, inspect the cited evidence and the original contract. Propose the smallest check or workflow change that would have caught the miss. Name the repository, harness, task type or explicit preference that limits its scope. Try the proposal on the original case, a second applicable case and an unrelated control. Use synthetic reproductions for cross-repository work and keep private evidence local. Promotion to a shared workflow is a separate reviewed change.
