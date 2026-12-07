# Contribute to Software Factory

Start with the [architecture walkthrough](docs/architecture.md) and its [offline example](docs/architecture.md#try-factory-offline). Run the offline tests from the checkout with `python3 -B -m unittest discover -s tests -v`.

GitHub Actions runs Verify Factory on pull requests, main and tags. To check a branch before opening a PR or while resolving a merge conflict, select the branch under **Actions → Verify Factory → Run workflow**.

Write docs, agent instructions, help and comments in [Factory's voice](skills/software-factory/references/voice.md), and follow the [documentation guide](skills/software-factory/references/documentation.md). Run changed examples and check links. For a comment that explains a workaround, verify its cause before changing the explanation.

- For a procedure that uses existing commands, start in the [skill's routing table](skills/software-factory/SKILL.md) and its linked references. Each row names the stage of work it serves. Check a neighboring request that should follow a different route.
- To change how Factory writes, edit [Factory's voice](skills/software-factory/references/voice.md). Test a change by having fresh agents write from the guide and asking a blind reader whether a person or a model wrote each passage.
- For judgment that applies on every route, such as raising a design choice or deciding which tests to keep, edit [engineering judgment](skills/software-factory/references/engineering.md) and keep the skill's summary of it in step.
- For a new command or a change to a gate, follow the registration in [the CLI](skills/software-factory/scripts/factory) to its workflow. Exercise the command as its caller uses it, including the failure or exit code the caller relies on.
- For a new harness or a change to role defaults, start in the [role walkthrough](docs/architecture.md#fill-a-role). Keep each adapter's restricted flags, and run a live turn of every role the harness can fill.
- For changes to installation or persisted state, test a previously installed layout or a record from an older writer. Exercise the relevant status, resume, release, or rollback command.

In the pull request, describe what you observed and which case would fail without the change. List the checks you ran. If the change affects model behavior or host integration, include the live results. Keep generated receipts and credentials out of the pull request. A code owner reviews changes before merge.

Run `python3 -B evals/qualify_upgrade.py /path/to/older/factory` to exercise the older installer and CLI in a disposable home. Run `python3 -B evals/qualify_routing.py /path/to/new/results --host codex` or `--host claude` with that CLI signed in to sample procedure selection from a clean project. The routing eval runs live model calls and records their decisions without running the selected procedures. Run it before and after a change to the skill's instructions and compare the two. To test whether new guidance actually saves the owner time, follow the [caller comparison pilot](docs/caller-comparison-pilot.md).

Add `--rehearse` to capture the agent's next message with no answer choices, and use `--case` to select a scenario. Read the replies and traces in the results directory to judge when the agent surfaces the expected action.
