# Architecture swarm

Use an architecture swarm to rebuild a codebase around a design the caller has approved. Several workers rebuild their own parts of the code at the same time and merge as they go. For steady cleanup of one area, run a [maintenance loop](maintenance.md) instead.

You are the orchestrator, the agent the caller asked. You keep the design, order the work and talk to the caller. A worker is a separate agent session with its own worktree. This page gives the result to reach and the limits to respect. Choose the method yourself, and let the workers choose theirs.

## Know when to stop

Stop when these four things are true of the branch the swarm is improving:

1. The code matches the approved design, and the code it replaces is deleted.
2. Users, stored data and other systems get the results they got before, except where the caller approved a change.
3. The repository's checks pass, and they reject code that breaks the design wherever a standard tool can detect it, such as an import that points the wrong way.
4. Workers have read all the code in scope. A reviewer who took no part in the work has read the finished code once, and the problems that matter from that review are fixed and checked.

A problem matters if it makes the program do the wrong thing, breaks the design, or would make a likely change slow or risky enough that fixing it deserves its own PR. Fix smaller problems, such as a vague variable name, in code you are already changing, and leave the rest. You can always find another small improvement, so don't keep the swarm running for them.

If the caller asks for a stricter finish, agree on what it means and roughly what it will cost before you start. If the caller sets a deadline, leave the branch working when it arrives and report what remains. If the caller wants a release by then, ship a tested version of what has merged first and treat the rest as a second release.

## Agree on the design

Find out what the system has to do, who depends on it, and which outside facts explain its odd parts. Then write one short page that a new engineer could read first. Name the modules, the decisions each one makes, the direction of their dependencies, and one way to solve each problem that keeps coming back, such as errors or storage. Prefer the design with fewer parts. If it is far from the current code or would be hard to undo, [compare it with a design made independently](engineering.md#generate-and-compare-designs).

Show the caller the page, the code you would leave out, each change that a user or another system would notice, and a rough number of PRs. Find out whether merging also deploys the code, and tell the caller if it does. Don't change production code until the caller approves. The approval also covers merging the work that follows from the page, unless the caller or the repository's rules say otherwise.

Ask the caller again if the design turns out to be wrong, or if a change would affect users or other systems in a way they haven't approved. Meanwhile, continue with everything that doesn't depend on the answer. If the caller will be away, settle your open questions and any permission prompts the workers will meet before they leave. Check how long each permission lasts, because macOS can ask for a password again partway through the night before it lets UI tests control an app. If the caller tells you to use your own judgment, leave a change that is a matter of taste as an open PR with before and after pictures.

## Record what the system does today

Before anyone edits the code, save what users and other systems get from it today, along with a command that compares a changed version with those results. The existing tests may already do most of this. Break the code on purpose once and confirm that the command fails. If the result depends on chance or timing, compare many different inputs, because one input can pass while others fail.

## Give each worker an area to own

Divide the code into areas that can change independently. Give each area to one worker, who reads it, decides what to change and carries the changes through to merged PRs. An owner can see which problems share a cause and fix them in one PR. Don't pass single findings from one worker to another to report, fix and confirm, because most of the time then goes to waiting. When two areas share an interface, have one worker merge it before the others build on it.

Start as many workers as there are independent areas, up to the number whose builds the machine can run. Do a job yourself when that takes less time than explaining it. To start a worker, follow the instructions for [your harness](roles.md#start-an-unattended-worker-on-each-harness).

In the brief, give the goal, the reason for it, the limits and a way to check the result. Leave out the steps. For example:

> You own `src/checkout`, from reading it to merged PRs. Make it match the design in `/path/to/design.md`. Checkout should ask the pricing module for tax, because checkout and billing each have a copy of the rule. Totals, receipts and saved orders have to stay the same, and `make replay` compares them with the original. Fix anything else that matters while you're there, in as few PRs as a reviewer can comfortably follow. Message me before you change something `src/billing` imports. Another worker will check the refund change before it merges, because it moves money. Time matters, so do other work while a slow test runs. When you're done, tell me what changed, how you know it works and what you left alone.

## Check the risky changes twice

The worker who makes a change runs the repository's required checks and the before-and-after comparison, and reads the whole diff. Most internal changes need nothing more, unless the repository requires a review.

Get a second check when a change touches saved data, money, security, concurrency, a public contract or anything a user sees, or when it deletes or rewrites tests. Use [`factory review`](local.md) or a worker who didn't write the change, and say what worries you. A test for a bug has to fail on the code that has the bug before its pass on the fix counts. When a comparison finds no difference, confirm that the program received the input the test claims to send, such as two taps close enough together to count as a double tap. After the problems are fixed, check the fixes and merge.

Merge each PR when it's ready, before other work conflicts with it. If a check is slow, combine several finished PRs in a temporary worktree and run it there once, before you merge them. Once they are all merged, confirm that the branch has the same Git tree as the version you tested. Each PR still needs the checks the repository requires. If merging deploys the code, land related PRs together and check the live result.

## Find out what the workers are waiting for

If many workers are idle, find out why before you start another. Look first for a slow test that every PR runs, or for a machine that is out of memory. Tell the workers which of these apply:

- Tests that need the same simulator, port or shared setting take turns through one lock file, at the same path for every worker and for any other swarm on the machine. Other builds can run together while there is processor time, memory and disk space for them. Heavy swapping means the memory has run out, even if the system reports some free.
- Have long test runs stop and report when their log has been silent for several minutes, because a hung run looks the same as a slow one.
- Delete the simulators and build folders you created once you have finished with them.
- If installed dependencies disappear from your worktree, a clean-up job may have deleted them while it looked idle. Install them again.
- Stop only the processes you started, by process ID. Write out the full path of anything you delete, because some hosts block a delete command that contains a variable.

If the swarm will run overnight on a laptop, check that it is plugged in and will stay awake.

Keep one file of notes outside the checkout, in a folder that isn't cleared when the session ends. Record the approved design, who owns each area, your decisions with their reasons, and what's left, so that a new session can continue from the file alone.

## Finish

When every area is merged, give the finished code, the design and the first three [conditions](#know-when-to-stop) to a reviewer who hasn't worked on the swarm. If the caller asked you not to merge, stop each PR when it is ready for review, let dependent work build on the open PRs, and have the reviewer read them combined in one worktree. Use the most capable model you have, from another vendor if you can, and ask for every problem that matters. Fix the ones that hold up, check those fixes and stop. Don't start a second full review. If the reviewer shows that the design itself is wrong, take the evidence to the caller instead of starting again.

Then tell the caller what a maintainer will find different, which behavior changed, which decisions were yours and not theirs, what you left alone and why, and what you couldn't check.
