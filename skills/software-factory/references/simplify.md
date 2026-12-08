# Simplification rounds

Choose the round count for the [implementation you are simplifying](../SKILL.md#choose-how-to-implement-a-change). Without `--rounds`, Factory runs three rounds. Put the user's requirements and confirmed facts in the task, and resolve the original base explicitly. Before simplifying, [choose checks](local.md#choose-the-baseline) that capture the branch's existing behavior. Run check-only commands against the real behavior and include the target repository's required checks. When possible, include an independent acceptance check whose oracle lives outside the editable source.

Start on a clean, committed, named work branch, preferably a dedicated worktree, and keep the state directory outside the checkout. Factory computes a common base, takes ownership of the checkout for the run, and allows edits to the paths the starting branch changes. To simplify across module boundaries, add a relevant file or subtree with `--allow PATH`. Git index entries marked assume-unchanged or skip-worktree can hide checked-out bytes, so this route requires visible index entries and clean, initialized submodules. Factory reports these conditions without modifying the index or submodule. Factory can inspect Git-visible changes. Host file permissions and the operator's isolated worktree govern access to other files.

If the user asks you to push each round, pass `--push REMOTE` with the work branch's remote. For local work, omit `--push`. This example uses a Python project, a `trunk` base and the `origin` remote.

```sh
factory simplify --repo . --base trunk --rounds 2 --task 'Preserve the parser contract and existing error messages.' \
  --check 'python3 -m unittest discover -s tests' --push origin
```

Pass one command and its arguments to each `--check`, with shell-style quoting, and repeat the option for more checks. If the repository requires a checkpoint title, pass one line with `--commit-subject TEXT`. Factory records the checked revision in its run receipt. `--timeout SECONDS` limits each verification command, and the simplifier's editing, assessment and repair turns have no Factory time limit. Factory [chooses the simplifier](roles.md#how-factory-chooses-a-default). Pass `--simplifier SPEC` to choose the harness or model for this run, or `--tier frontier` for a change with substantial risk.

The first message of each fresh session comes from the [canonical prompt](reconsider-from-first-principles.v1.txt), and the runner supplies the requirements, edit scope and branch evidence separately. Editing and repair turns can change worktree files and run local tests in a sandboxed shell that cannot write Git metadata. With Claude Code, Auto evaluates each shell request, and the host needs a working Claude Code sandbox. With Codex, the shell has no network access, and temporary files go to a private per-turn directory. With Devin, the sandbox can write only the checkout and a private per-turn temporary directory, and the session starts outside the checkout so the branch's own Devin hooks don't run. Devin's shell can reach the network, and the run reports that reduction. Factory runs its own checks and owns Git commits and pushes. A resumed run keeps the [harness](roles.md#what-each-harness-provides), model and tool profile it started with. Factory returns actual check output to the same session, and each assessment resumes that session read-only. A failed check or a reported gap in required behavior forces repair even when the model claims success, and a verified assessment must explicitly report that it found no contract gaps. A round can attempt two repairs before stopping with its artifacts intact.

Factory commits only a checked tree. For a push run, it compares the remote baseline, pushes a fast-forward update to the named work branch and reads back its head. A clean round counts once its existing commit is on the remote. Each completed round records its session, revisions, logs and publication receipt. The command exits after the selected rounds. For full delivery, run `factory review` on the entire final branch and verify the required behavior.

## Recovery

A completed run reports its ID, target count and checkpoints. A pending run reports the reason, with its run ID when available. A successful run exits 0, and a pending or released run exits 2. Use `--status` to inspect a run's count and checkpoints.

```sh
factory simplify --resume RUN_ID --status
factory simplify --resume RUN_ID
```

Inspecting a completed run checks the current branch and, for a push run, the remote tip. A changed head gives a stale status and keeps the historical receipts. Use the same state directory for every command. Before launching another turn, resume checks for successful provider calls, existing commits and pushes whose receipts were lost. The run marker is Factory's default commit subject, `Factory simplify round N [RUN_ID]`.

| Situation | What to do |
| --- | --- |
| Before Git created the commit, for example after a hook rejected its title | Retry with `--resume RUN_ID --recover --commit-subject TEXT`. The title applies to this checkpoint and later rounds. |
| After Git created a commit whose message has no run marker | Inspect the local commit. To accept that exact commit on resume, pass `--accept-checkpoint FULL_SHA`. Its parent, tree, branch and clean worktree must match the checked round. |
| During a provider call | Inspect its receipt, the worktree and any active process, and fix login or environment problems. If the first call left partial edits, save them and restore the round's clean starting commit. Resolve any surviving writer or independently moved branch. Retry with `factory simplify --resume RUN_ID --recover`. |
| You want to retire the stopped run | Pass `--release` with the run ID to release the run and keep the worktree. |

Logs can contain source and command output and stay in private local Factory state by default. A check result applies to the named commands, inputs and revision. A simplification pass alone is no evidence for a behavior no check exercised.

When a remote rejects an already-committed subject during publication, keep the rejection, release the stopped run, and prepare a compliant branch before starting a new run. Publication retries the recorded SHA. A publication receipt identifies the checked commit on the named remote. Git hooks run normally. If a hook changes the local worktree while Git is pushing, the remote can already hold the checked commit when Factory reports the local mismatch. Inspect both heads and the hook result before resuming.
