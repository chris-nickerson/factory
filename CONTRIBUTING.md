# Contribute to Software Factory

Start with the [architecture walkthrough](docs/architecture.md) and its [offline example](docs/architecture.md#try-factory-offline). Run the offline tests from the checkout with `python3 -B -m unittest discover -s tests -v`.

GitHub Actions runs Verify Factory on pull requests, main and tags. To check a branch before opening a PR or while resolving a merge conflict, select the branch under **Actions → Verify Factory → Run workflow**.

For any change to docs, agent instructions, help or comments, use the [Factory writing guide](skills/software-factory/references/documentation.md). Run changed examples and check links. For a comment that explains a workaround, verify its cause before changing the explanation.

- For a procedure that uses existing commands, start in the [skill's routing table](skills/software-factory/SKILL.md) and its linked references. Check a neighboring request that should follow a different route.
- For a new command or a change to a gate, follow the registration in [the CLI](skills/software-factory/scripts/factory) to its workflow. Exercise the command as its caller uses it, including the failure or exit code the caller relies on.
- For a new harness or a change to role defaults, start in the [role walkthrough](docs/architecture.md#fill-a-role). Keep each adapter's restricted flags, and run a live turn of every role the harness can fill.
- For changes to installation or persisted state, test a previously installed layout or a record from an older writer. Exercise the relevant status, resume, release, or rollback command.

In the pull request, describe what you observed and which case would fail without the change. List the checks you ran. If the change affects model behavior or host integration, include the live results. Keep generated receipts and credentials out of the pull request. A code owner reviews changes before merge.

Run `python3 -B evals/qualify_upgrade.py /path/to/older/factory` to exercise the older installer and CLI in a disposable home. Run `python3 -B evals/qualify_routing.py /path/to/new/results --host codex` or `--host claude` with that CLI signed in to sample procedure selection from a clean project. The routing eval runs live model calls and records their decisions without running the selected procedures.

Add `--rehearse` to capture the agent's next message with no answer choices. Use `--case` to select a scenario. Read the replies and traces in the results directory to judge when the agent surfaces the expected action.
