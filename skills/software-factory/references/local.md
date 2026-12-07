# Verify a change locally

<a id="local-change-and-verification"></a>

A check that passed yesterday says nothing about today's code unless both ran against the same files. The local workflow keeps that link. You write down what the change must do and the commands that show it, Factory freezes them as a contract, and each result it records carries a fingerprint of the workspace it saw. Edit a file the check could read and the earlier result turns stale instead of vouching for code it never ran.

Inspect from the target checkout. For a diagnosis-only task, stop when you can identify the cause or name the observation that would distinguish the remaining explanations. If the task needs no code change or the fix already exists, report the evidence directly.

1. Record the scope, applicable instructions, existing edits and intended base. Keep unrelated user edits out of commits.
2. [Write the contract](#write-the-contract) before editing. If viable designs would need different checks, [settle the choice](engineering.md#consequential-design-choices) first.
3. Start the run with `factory start` and save the returned run ID. If the branch contains unrelated changes, repeat `--path` for each path under review. Factory still checks freshness against the whole source set. For full delivery, pass the intended base and require review.
4. Capture the [baseline](#choose-the-baseline) that fits the task. Implement the scoped change and rerun the saved checks. Read the raw logs and confirm they show the behavior you meant to check.
5. If the task requires review, run `factory review` on the final candidate. Factory [selects specialists and verifies findings](#how-review-findings-affect-the-gate). After repairs, rerun any affected verification.

The evidence commands return JSON. Exit 0 means the command succeeded or the evidence gate passed, 1 a checked failure, and 2 the result is incomplete, stale or blocked. When setup prevents a real observation, name the check and keep the claim open. A GUI check needs a real driver or an identified human observation. A mock verifies behavior up to the boundary it replaces.

## Write the contract

Save the contract, a JSON list of claims, and any independent oracle outside the checkout. Give each claim a unique `id`, an `expect` result, and either an `argv` argument list or a Python `oracle`. Choose commands that exit nonzero when the claim fails. A check can set a working directory relative to the repository. To use shell expansion, call a shell explicitly.

This contract checks a public library function through a consumer, with a separate engineering check:

```json
[
  {"id":"addition","expect":"consumer receives 5 and -1 for the specified input pairs","oracle":"consumer.py"},
  {"id":"suite","expect":"required repository unit tests pass","argv":["python3","-m","unittest","discover"]}
]
```

Factory copies an oracle into the frozen run contract and runs it in a separate Python process with the target as its working directory. Import the target as a real consumer would. For a local source import, add `os.getcwd()` to the oracle's module search path. Let failed assertions and other errors exit nonzero. For an external service, verify the responding build's identity inside the oracle. Keep the contract and any attached state outside the workspace.

For build-only, configuration, documentation or unusual tasks, choose a fitting consumer or artifact check. An independent Python oracle can call any installed runtime. A target can declare repeatable command candidates as argument arrays in the `[checks]` table of `software-factory.toml`. `factory inspect` reads them, and you pick a fitting check for the contract.

## Run the checks

For a check-only run, save the contract as `../contract.json` and run this from the project directory:

```sh
run=$(factory start --repo . --task "Verify addition" --contract ../contract.json |
  python3 -c 'import json,sys; print(json.load(sys.stdin)["run"])')
factory check "$run"
```

For delivery with required code review:

```sh
factory inspect --repo .
run=$(factory start --repo . --task "Fix incorrect addition" --require-review --base HEAD \
  --contract /path/to/contract.json | python3 -c 'import json,sys; print(json.load(sys.stdin)["run"])')
factory check "$run"
factory review "$run"
factory status "$run"
```

Use the `run` field in later commands. Set `--timeout` on `factory check` to limit each command in the contract. If the host stops waiting before checks finish, run the check in a persistent background session and collect its output and exit status there.

After an interrupted or failed run, retry claims that still need passing evidence:

```sh
factory check "$run" --remaining
```

Factory reuses a pass when the workspace fingerprint matches and the saved log is intact. Run the full check for a fresh observation, including after an external service changes.

A run tracks the Git source set: staged content, tracked working files and unignored untracked files. In a plain folder Factory hashes the file tree. Put generated outputs in the repository's established ignored directories or outside it. If the subject differs after a check, that attempt is blocked. Receipts persist under `FACTORY_STATE_DIR` or the user's XDG state directory. Use one state directory for every invocation on a worktree so Factory coordinates them through one lock. Other applications can still write to the worktree.

### How review findings affect the gate

`factory review RUN_ID` always runs Correctness. On the first round, a separate selection turn examines the scoped diff and task and chooses up to two of Completeness, Quality, Security, Reuse and Compliance. Each specialist reads the same scope in a fresh, read-only session. [Reviewer role and model selection](roles.md#how-factory-chooses-a-default)

After a specialist review returns `CLEAR` or `FINDINGS`, later rounds of that saved run use Correctness only and still verify findings. If the first attempt is blocked, retry it with specialist selection.

A fresh verifier traces each proposed blocker to its source and tests the strongest case for and against it. One separate turn verifies suggestions together. Factory drops false positives and reports confirmed findings at their verified severity. A confirmed blocker yields `FINDINGS`. If no blocker is confirmed and any proposed blocker remains unresolved, the result is `BLOCKED`. Otherwise the result is `CLEAR`. Unresolved suggestions are reported as such and are advisory.

The review receipt records the selected lenses and links to the individual turns. The report and its verdict apply to the reviewed workspace fingerprint. Use `factory review RUN_ID --single` for a quick general review in one session. That pass reports its own verdict directly.

### Keep slow checks fresh across unrelated edits

By default, any change to the workspace makes every check result stale, including a commit that leaves the files unchanged. When a claim's command reads only file contents, add `ignore` to the claim. Factory then fingerprints files outside the listed paths, without HEAD or the index, so a commit or an edit to an ignored path keeps that result fresh, and `factory check "$run" --remaining` reruns only the claims the change affected. Each entry names a file, a directory such as `Docs/`, or a glob such as `*.md`, whose `*` also matches across directories. Use `"ignore": []` for a check that can read any file but no Git history. A file added outside the ignored paths still makes the result stale.

List only paths the command can't read. A Release build can ignore `Tests/` and `Docs/`; a unit suite that loads fixtures from `Tests/` must not ignore them. Leave `ignore` out of a claim that reads Git history or the index, such as a version stamp from `git describe` or a check of `git diff --cached`. The review always uses the whole workspace fingerprint. `factory status` shows each claim's `ignore` list beside its result.

## Choose the baseline

For a bug fix or new behavior, exercise the reported failure or missing behavior through the public entry point, then replay that case after the change.

For a behavior-preserving refactor, capture a passing example on the original implementation. Replay the same inputs against the candidate and compare observable output, errors or side effects. If a contract crosses a release or process boundary, exercise the consumer that depends on it. For a saved format, keep a record written by the released version and open it with the candidate. A candidate reading its own output covers a different case.

For a performance claim, define the operation the user waits for, a representative workload and the metric. Check that both versions complete the same amount of correct work inside the timed interval, including deferred work and failures. Match meaningful settings and cache state, alternate repeated baseline and candidate runs, and report the unit, median and spread. If variation obscures the difference, report it as inconclusive. A contract can run the project's benchmark and keep its raw samples beside the correctness result.

For a check that enforces a requirement, choose a valid input and a known violation from the requirement or the last accepted release, and run both through the command or service deciding whether work proceeds. A passing build on valid input cannot show that the check still blocks a violation. Assert the outcome its caller uses: the rule can move between files, and a CI job may treat every nonzero exit alike. For an intentional policy change, choose examples on either side of the changed boundary. Reuse existing evidence when it already shows both outcomes.

## When a model controls the outcome

Identify the decision the user depends on and where it happens. Use deterministic checks for guarantees the runtime enforces, including any side effects it prevents. If success also depends on a model interpreting input, choosing an action or stopping, put a real model run through that decision in the contract. A reviewer model reading the diff or a scripted model response exercises a different boundary.

Start with the project's eval runner, supported model and normal inputs. Choose a case that could disprove the claim and an observable outcome, such as the resulting artifact, action trace or scored response. A local fixture can stand in for external effects; record what it replaces. To claim an improvement, run a baseline or simpler candidate under the same conditions. A passing baseline leaves that improvement unproven.

To claim generality, use contrasting inputs. Include other supported models when their behavior matters to the claim, and repeat trials to estimate reliability. Record the revision, model and settings, cases, outcomes and trial counts, and limit the conclusion to what those runs sampled. If a required model or harness is unavailable, keep that claim open and finish the checks that can run.

## Later outcomes

When the user reports a correction or real-world outcome, record it, optionally with `--evidence TICKET_OR_ARTIFACT`:

```sh
factory outcome RUN_ID --note "what happened"
```

Factory stores the reference as text. Run `factory outcome RUN_ID` to see the observations and evidence-bearing revision fingerprints, even after checkout removal. With several checked revisions, select one with `--subject FINGERPRINT`. Repeating the same observation and reference on one revision returns the original record.

When asked to learn from feedback, inspect the cited evidence and the original contract. Propose the smallest check or workflow change that would have caught the miss, and name the repository, harness, task type or explicit preference that limits its scope. Try the proposal on the original case, a second applicable case and an unrelated control. Use synthetic reproductions for cross-repository work and keep private evidence local. Promotion to a shared workflow is a separate reviewed change.
