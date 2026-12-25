# Architecture swarm

An architecture swarm rebuilds a repository into the one its maintainers would write if they started today, knowing everything the current code has taught them. It begins by deciding what that design is. Then many workers read every file, record each place where the code differs from the design or is harder to change than it needs to be, and fix all of it.

Use a [maintenance loop](maintenance.md) to improve an area for a few hours or rounds. That loop ships one worthwhile change after another until its deadline or number of rounds. A swarm changes boundaries and contracts between modules, merges those changes, and stops only when the evidence below is complete. It can cover part of a repository if the caller names one.

Tell the caller before you start that a swarm reads the whole scope several times and can run for a long time. Give the number of files in scope. If the caller sets a deadline or a spending limit, keep to it and report the swarm as unfinished when it runs out.

## Know what finished means

Two excellent engineers will disagree about some of any codebase, so "nobody would change anything" can't be the test. The swarm is finished when **no proposed change survives argument**.

A proposed change is a finding. It names what the current code will cost someone making a later change, and an alternative that costs less overall. A finding closes in one of two ways:

- **fixed**: the change is merged into the branch the swarm is improving;
- **refuted**: someone showed that the cost isn't real, or that the alternative costs more.

"Too small", "out of scope", "acceptable for now" and "follow-up" don't refute anything. A misleading local variable name is a finding, and the swarm fixes it. When two choices really cost the same, choose one, write it into the linter's configuration or the contributor guide, and apply it everywhere. Otherwise one worker will undo what another did.

You don't decide whether the swarm is finished. `factory swarm` does, from a log of what was read, found, fixed and proved. In this example, `LOG` is the path of that log and the swarm is improving `main`:

```sh
git fetch origin main
factory swarm LOG --repo . --commit origin/main
```

It reports `UNFINISHED` and lists what is missing in `unmet`, with up to 50 unread paths and open findings to assign next. It reports `READY_FOR_OWNER` when only the owner's own reading remains, and `FINISHED` after that. Given a log, the command exits 0 only for `FINISHED`. Fetch first every time, because the command judges the commit your checkout knows about. Before you announce either of the last two, confirm that the forge shows the reported `commit` as the branch's head. `factory swarm` can check that evidence exists and still applies to the commit. It can't tell whether a reader paid attention, so [planted flaws](#prove-the-swarm-is-finished) test that.

## Set up the swarm

The **orchestrator** is the agent the caller asked. It assigns work, writes the log and talks to the caller. It never edits the repository's code or clears a finding itself. Every other job goes to a **worker**, a fresh session with a clean context, a short brief and its own worktree if it edits. [Start each worker](roles.md#start-an-unattended-worker-on-each-harness) with a mechanism that works unattended. Readers can run in parallel up to the host's limit. Workers that edit can run in parallel when their files don't overlap. They also [share a machine](#share-the-machine), so plan for that before you start any. Give the architects and the final reviewers the most capable models available. A cheaper model can read or fix, as long as it finds the [planted flaws](#prove-the-swarm-is-finished) too.

Give each swarm its own folder, named for its date and scope. Keep the log there as `log.jsonl`, with the workers' notes and the behavior drivers beside it. A later swarm starts a new folder, so that it doesn't inherit old approvals and exclusions. Without a log, the command prints the `folder` where this repository's swarms go and the `logs` it already has:

```sh
factory swarm --repo .
```

The folder is in Factory's state directory, and every worktree of the repository gets the same one. Don't keep a swarm in the repository's `.git` directory, because some hosts refuse a worker's writes there. Don't use a session's temporary directory either, because the swarm outlasts the session. Have each worker save the scripts and results that support its report in its own subfolder there, such as `evidence/fixer-2`. Copying them out of temporary storage later is easy to get wrong.

Only the orchestrator appends to the log. Workers return their entries in their reports. To resume a swarm, find its log in `logs`, run `factory swarm` on it and read the newest notes before you assign anything. [The entries](#log-entries) are listed at the end of this page.

Write down the commit the swarm starts from in the notes. The behavior baseline, the change trials and the final report all compare against it.

Read the target repository's instructions first. Its ticket keys, commit conventions, required checks and required approvals bind the swarm. If every PR needs a person's approval, say so before starting and agree with the caller how approvals will keep up. Check, without changing anything, that the forge account in use can open and merge PRs there. For GitHub, run `gh repo view OWNER/REPO --json viewerPermission`; `WRITE` or higher is enough. If it can't, ask the caller which account the swarm may use, and put the answer in every brief that opens or merges a PR. If the caller will be away while the swarm runs, first have a worker try each tool that may ask for permission, such as one that controls a simulator or a browser, so that the caller can answer. A permission may cover only one device, so set up the devices first and have later workers reuse them. Check too that the machine is plugged in and won't go to sleep.

### Share the machine

When builds or tests need something only one worker can use, such as a simulator, a port or a setting that every copy of the app reads, have the workers take turns. Give every brief the path of one lock file in the swarm's folder, and have the worker run each build through `lockf -k LOCK COMMAND` on macOS or `flock LOCK COMMAND` on Linux. If another swarm uses the same thing, agree on one lock file for both. A script that a worker copies must keep the lock's path, because a copy of the lock protects nothing. Lock each build by itself, not a whole series. A lock that waiters check every few seconds can leave one of them waiting while another worker takes it again and again.

Builds that only share the processor, memory and disk don't need to take turns. Check how much of each is free, counting other work on the machine, and run as many at once as there's room for. Check swap too, because a machine can report free memory while it is swapping heavily. Always let each swarm run one, even when the processor and memory are busy, because a swarm that waits for a quiet machine may never start. Disk space is different: if a build won't fit, clear space before starting it. A test runner or a script can fill every core by itself, so give each worker a limit on how many processes it runs at once. If builds wait in a queue, serve them in the order they arrived. When another swarm shares the machine, agree how many cores each one uses.

Put these rules in every brief that runs commands:

- Stop only processes you started, by process ID. Matching a name, as `pkill -f` does, can also stop another swarm's work.
- Shut down a simulator that only you use while your test waits in a queue. Leave a shared one to whoever holds its lock. Once you've saved your evidence, delete the simulators and build folders you created that nobody still needs. Many workers' leftovers can fill a disk.
- Write out the full path of whatever you delete. Some hosts block a delete whose target is a shell variable.
- Install dependencies in your own worktree. A link to another worker's copy breaks if that copy is removed or rebuilt. If yours go missing, a clean-up job on the machine may have cleared them while you were idle. Install them again.

## Decide the design first

Cleaning every file of a badly divided system leaves a clean, badly divided system. So no worker changes production code until the caller has approved a target design.

1. **Write down what the system must do.** List its users, the operations they rely on, the limits it must respect and the facts that forced odd-looking code, such as a provider's quirk. Read issues, incident notes and Git history as well as code. Describe results, not modules, so that the list doesn't smuggle in the current design.
2. **List what outsiders depend on**: public APIs, command output, stored data, events, configuration and anything another repository reads. Everything else is internal, and the swarm may change it freely.
3. **Record current behavior.** For each operation, write a driver that calls the public entry point with ordinary and awkward inputs and prints every observable result, as in [a maintenance proof](maintenance.md#prove-the-change-before-you-ship-it). Break the code on purpose to confirm that each driver notices. Keep the drivers in the swarm's folder, outside every checkout. An odd branch may be a requirement nobody wrote down, and the drivers are how you find out before a customer does.
4. **Design it blind.** Give the list of requirements to at least two architects who haven't seen the code, from different vendors when you can. Start each one with the harness's [non-interactive mode](roles.md#start-an-unattended-worker-on-each-harness), in its own folder outside the repository that holds only its brief and the requirements. Codex needs `--skip-git-repo-check` there. A background worker started from the repository isn't blind, because the host can show it the repository's instructions and recent commits before it reads your brief. Each designs the system from scratch. Then [compare the designs](engineering.md#generate-and-compare-designs) with each other and with the code. Adopt each difference or refute it.
5. **Write the target page.** Draft one short page for the repository that a new engineer could read first. It names the modules and the decision each one owns, which way dependencies point, how the recurring problems are solved, such as errors, configuration and storage, and the outside constraint behind anything that looks odd.
6. **Have the page challenged.** Give a fresh worker the page, the designs and the comparison, choosing another vendor's model when you can. Ask it to refute each difference you adopted, overturn each one you refuted, and check every line of the page against the code, starting with the parts the comparison read least closely. Check each objection yourself or with another worker, then adopt or refute it before the caller sees the page. If the objections led you to rewrite much of the page, have another fresh worker check the rewrite and your refutations once, because new text brings new mistakes. Ask that worker for cuts too, so that the page stays short.

Prefer the design with fewer parts. An interface with one implementation, a layer that only forwards calls and a setting nobody changes are findings, whatever pattern they come from. The target should also use the platform's and the ecosystem's current tools where they replace code the repository maintains itself.

Show the caller the target page, the paths you propose to leave out and why, such as vendored or generated code, and each outside contract you want to change with its migration. An exclusion leaves out whole files or directories. To protect something inside a file, such as an approved look or the owner's wording, make it a rule on the page. Ask for approval, and say that approving the page also lets the swarm merge the changes that follow from it once their gates pass. If the caller says not to merge, stop each PR at ready for review. The swarm can't finish until those PRs merge.

Save the approved page in the swarm's folder, where every worker can read it, and log the exclusions. If the approval included planned changes, commit the page after they merge, so that it's true when it arrives. Then log the approval as the `target` gate, with the caller's name in `by`. An approval covers one version of the page and one set of exclusions, so commit the page exactly as the caller approved it. A notice that the code hasn't caught up yet would have to come out before the end, and removing it would void the approval and every final pass. An exclusion can't be withdrawn, because earlier approvals and final passes didn't cover its files. To widen the scope, start a new swarm in a new folder. If work shows that the design is wrong, stop the changes that depend on it, explain what you learned and ask again. Once a changed page is approved, log a `reopen` entry with the commit that changed it and every path whose place in the design moved, because those files were read against the old page. An outside contract that wasn't in the approval always needs its own.

## Let the build enforce the design

Turn every part of the target that a tool can check into a check that fails CI: dependency direction, import cycles, unused code, strict types, formatting and duplicated code. Use the ecosystem's standard tools before writing one. For each rule, add a violation on purpose and confirm that CI rejects it.

Existing violations go in a baseline that can only shrink, and the swarm empties it. A suppression that remains at the end is a finding.

## Read everything

Start reading as soon as the caller approves the design. Readers need no build, simulator or lock, so they can work while the baseline and the first changes are still under way. Begin with the files that no planned change will rewrite, and leave the others until those changes merge, because a changed file has to be read again. Give the readers the list of planned changes too, so that they don't report what one already fixes.

Divide the scope so that a worker can read its share closely. Every file is read at the `code` level: names, functions, types, error handling, comments and tests. Every directory is read at the `design` level: what the group owns, what it exposes, what it depends on and whether its files belong together. The repository's root directory is the system level. Tests, build files, CI and documentation are read like everything else.

Give each reader the target page, the paths, the commit, the `read` and `finding` lines from [the log entries](#log-entries) and these instructions:

> Read every line you were assigned. Report everything you would change, however small, as long as you can say what the current code costs someone making a later change and what would cost less. Look for a decision made in two places, a dependency that points the wrong way, a name that misleads, an invalid state the types allow, a function you had to read twice, a second way of solving a solved problem, a test tied to internals, defensive code for a case that can't happen, and anything with no reason to exist. The repository's current habits are not a defense. Neither is a pattern's reputation. If you find nothing, say what you checked. Return a `read` entry for the files you read in full and a `finding` entry for each change, in exactly the format shown. Put how you know in the finding's `note`.

Readers use a commit on the branch the swarm is improving, and the log records it. When a file changes later, `factory swarm` counts it as unread again, along with every directory above it. Git can't see that a changed function affects its callers in other files. When a change alters what a module promises, log a `reopen` entry with the merged commit and the modules that depend on it. The commit must be on the branch, and each path must exist in it. Readings of those modules count only if the reader had that commit.

## Fix from the outside in

Move boundaries first, then modules, then functions. Polishing a function that the next change deletes is wasted work. Group findings that share a cause and remove the cause. For changes that depend on each other, keep a [multi-stage plan](plans.md). Make one change wait for another only when it needs the other's result or edits the same files. Build the rest at the same time.

After a round of reading, and before anyone edits, have one fresh worker check all the open findings together. It argues against each one, corrects any proposed fix that would break something or do more than it needs to, and says what would prove the fix safe. Then it groups the findings into PRs, lists each PR's files and gives an order to any that share a file. A reader sees only its own share, so this is where overlapping findings and conflicting fixes come to light. If this worker refutes little or nothing, whoever fixes a finding should argue against it again before changing code. When two findings describe the same problem, fix them together and log a resolution for each with the same merged commit.

Three different workers handle each finding: one reports it, one fixes or refutes it and one confirms the result. Whoever fixes it works in a separate worktree and changes only the files the brief assigns. A change that moves a shared interface merges alone, before work that builds on it starts. Finish each migration by deleting the old way. Two patterns for one job are worse than either.

The worker who made a change stops at a PR that is ready to merge. The orchestrator merges the commit that was confirmed, once all of these hold:

- the behavior drivers match the baseline, or each difference is one the change set out to make and is recorded in the notes;
- a changed outside contract is one the caller approved, and its migration works on data or a client from the released version;
- the repository's required checks pass, and any approval it requires is in place;
- an independent `factory review` in a [local run](local.md) has read the diff, with every confirmed finding fixed. Name the target page in the run's `--task` and say that it overrides the patterns of the surrounding code, because the reviewers otherwise expect new code to match its neighbors;
- the confirming worker sees that the finding is gone and that no sibling of it remains elsewhere.

When a behavior check is slow or needs a device that every worker shares, such as a browser suite on one graphics card, run it once on several confirmed changes merged together in a scratch worktree. If something differs, leave changes out one at a time to find the cause. Before merging each PR, check that its head is still the commit that was tested. If the caller needs the machine for other work, offer to save these checks for one run at the end. Until that run passes, leave finished PRs unmerged where a merge publishes something, and tell the caller that a problem found that late takes longer to trace.

Log the resolution with the merged commit. A squash merge creates a new commit, so use that one. The fix counts only if it changed something and merged after the commit the finding names. No later change reopens a finding, fixed or refuted. A changed file is unread instead, and its next reader logs whatever is wrong with it as a new finding. That holds even if the change puts back contents that someone read before. If a finding asks to reverse an earlier fix, the design left a question open. Settle it once, as [above](#know-what-finished-means), before anyone edits the code again.

Keep PRs small enough to review, and follow the [PR review workflow](delivery.md#pr-review-workflow). Avoid files that other people's open PRs change until those PRs close. Remove each worktree when its change has merged.

Repeat reading and fixing until `factory swarm` reports no unread paths and no open findings.

## Prove the swarm is finished

An empty list of findings may only mean that the readers got tired. These gates test that. Log each result with its evidence, including failures. The latest result counts.

Every gate except `target` and `planted-flaws` describes the files of one commit, so any later change to them makes its result stale, even one that is undone again. Run the cheap ones first: `rules` and `behavior`, then the final passes described below, and `redesign` and `change-trial` once the passes are clean.

| Gate | What must be true |
| --- | --- |
| `target` | The caller approved the current target page and exclusions. |
| `rules` | CI passes on this commit with no baseline and no suppressions that lack an outside reason, and it rejects each planted violation. |
| `behavior` | The drivers match the original baseline on this commit, apart from the listed, intended differences. |
| `redesign` | Fresh architects, [started as blind](#decide-the-design-first) as the first ones, designed the system from the requirements alone, and every difference from the finished code was logged as a finding. |
| `change-trial` | Fresh agents made the same three or more realistic changes in the original and the finished code. Compare the files they touched, wrong turns, defects and time. The finished code was easier to change. |
| `planted-flaws` | The brief and models you will use for the final passes found every flaw hidden in a copy of the code. |
| `owner` | The person who approved the target would change nothing. They can ask another engineer to do the reading. The evidence then names that engineer, and anything the engineer finds is logged under the approver's name. That engineer can't fix, refute or confirm it. |

For `change-trial`, take the changes from the repository's backlog or history rather than inventing ones the design suits. If the original was as easy to change, the swarm only made the code prettier. Find out why and return to the design.

For `planted-flaws`, have a worker hide at least ten flaws in a disposable copy, from a misleading name to a rule split between two modules, and keep the list from the reviewers. If the reviewers miss one, improve the brief or the division of work and plant different flaws. The brief includes how the work is divided. Save each version as a separate note, and log the note's name with the models that were tested. `factory swarm` counts a final pass only if it used that brief and one of those models.

For the **final passes**, use reviewers who can't be influenced by the work so far. Each is a fresh reviewer who took no other part in the swarm and hasn't seen the log. Give a reviewer the repository at one commit and one instruction: find a single change you could justify to a principal engineer. A reviewer can split a large repository among its own workers, but it must cover all of it, and findings are logged under the reviewer's name. List their IDs in the pass entry, or an empty list if there were none, so that an interrupted report can't pass for a clean one. Log the pass and its findings with the commit the reviewer read, even if the branch has moved since. Give each finding a new ID, even when another worker reported the same problem. Use at least two vendors' models when they are available, and tell the caller when they weren't. The swarm needs three passes in which nothing survives argument, all on the same files. One upheld finding leads to a fix, the fix changes the files, and the count starts again.

When the report says `READY_FOR_OWNER`, give the caller the target page and a reading order. Log the `owner` gate only from their own words, under their name and as the last entry. Anything logged after it means they need to look again.

Whenever a final pass or the owner finds something, don't stop at the fix. Search for every sibling, work out why the readers missed it, add a CI rule if a tool could have caught it, add a flaw of that kind to the planted set and run `planted-flaws` again.

## Log entries

Each line of the log is one JSON object. `by` names the worker, and each worker keeps one name. `commit` is the full ID of a commit on the branch the swarm is improving, never a branch name or `HEAD`. Paths are relative to the repository root, a directory in a `code` reading covers the files under it, and `.` is the root. Any entry can carry a `note`.

```json
{"kind":"exclude","paths":["vendor"],"reason":"Copied from upstream"}
{"kind":"gate","gate":"target","path":"docs/architecture.md","by":"caller","commit":"COMMIT","passed":true,"evidence":"Approved in chat, 24 December"}
{"kind":"read","level":"code","by":"reader-4","commit":"COMMIT","paths":["src/billing/refund.py"]}
{"kind":"read","level":"design","by":"reader-5","commit":"COMMIT","paths":[".","src/billing"]}
{"kind":"finding","id":"tax-rule-twice","by":"reader-4","commit":"COMMIT","paths":["src/billing/refund.py"],"cost":"A tax change must be made in two places","better":"Refunds call the invoice's tax rule"}
{"kind":"resolution","finding":"tax-rule-twice","outcome":"fixed","by":"fixer-2","confirmed_by":"checker-1","commit":"COMMIT"}
{"kind":"finding","id":"split-parser","by":"reader-5","commit":"COMMIT","paths":["src/import/parse.py"],"cost":"The function has two jobs","better":"Split it in two"}
{"kind":"resolution","finding":"split-parser","outcome":"refuted","by":"checker-1","confirmed_by":"checker-3","reason":"Both callers need the whole result"}
{"kind":"gate","gate":"planted-flaws","brief":"brief-2.md","models":["MODEL"],"by":"checker-2","commit":"COMMIT","passed":true,"evidence":"notes/planted-2.md"}
{"kind":"reopen","commit":"COMMIT","paths":["src/checkout"],"reason":"Refund totals now include tax"}
{"kind":"pass","by":"final-1","brief":"brief-2.md","model":"MODEL","commit":"COMMIT","findings":[]}
```

`factory swarm` rejects a line it can't use and names it. Correct that line. Otherwise leave earlier lines alone and append. If a fix turns out to be wrong, log a new finding.

## Report

While the swarm runs, tell the caller when a stage ends, when the target needs a decision and when a contract would change. Give the counts from `factory swarm` rather than an impression of progress.

At the end, report:

- the status `factory swarm` printed and the commit it judged;
- what a maintainer does differently now, with the `change-trial` results;
- every intended change in behavior, and every contract that changed with its migration;
- the net production lines added or removed since the commit the swarm started from, leaving out tests, documentation, configuration and generated code. If production code grew, say what the added lines buy. Leave out work that other people merged in the meantime. The number is information, not a goal, so never give it to a worker as a target;
- what was excluded, and any assurance that was reduced, such as final passes from one vendor;
- if the swarm is unfinished, what `unmet` lists and why it stopped.
