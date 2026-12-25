# Architecture swarm

Suppose an online shop calculates tax in `src/checkout` and again in `src/billing`. Over two years the copies have drifted apart, and a refund can come out a cent smaller than the charge on the receipt. The cent is quick to fix. The trouble underneath is that no part of the code owns the tax rule, and discounts, currencies and stored orders are in the same state.

An architecture swarm rebuilds a codebase like that one. The caller, who is the person asking for the swarm, approves a single design for the whole codebase. Several workers then rebuild their own parts of the code to match it, all at the same time. A worker is a separate agent session with its own worktree. If the caller wants steady cleanup of one area instead, run a [maintenance loop](maintenance.md).

You are the orchestrator, the agent the caller asked. You keep the design, order the work and talk to the caller. This page describes the result to reach and the limits to respect, and you and the workers choose how to get there.

## Know when to stop

Stop when four things are true of the branch the swarm is improving:

1. The code matches the approved design. In the shop, one pricing module calculates tax, checkout and billing both call it, and the two old copies are deleted.
2. Users, stored data and other systems get the results they got before, except where the caller approved a change.
3. The repository's checks pass, and they reject code that breaks the design wherever a standard tool can detect it, such as an import that points the wrong way.
4. Workers have read all the code in scope, and a reviewer who took no part in the work has read the finished code and found no problem that matters.

A problem matters if it makes the program do the wrong thing, breaks the design, or would make a likely change slow or risky enough that fixing it deserves its own PR. The two tax rules matter. A vague variable name beside them doesn't, so the worker who is already editing that function renames it, and nobody opens a PR for the one in the next file. Some small improvement can always be found, and a swarm that waits for the last one doesn't finish.

A caller may ask for a stricter finish or set a deadline. Agree on what the stricter finish means and roughly what it will cost before you start. When a deadline arrives, leave the branch working and say what remains.

## Agree on the design

Find out what the system has to do, who depends on it, and which outside facts explain its odd parts. Then write one short page that a new engineer could read first. It names the modules, the decisions each module makes, the direction of their dependencies, and one way to solve each problem that keeps coming back, such as errors or storage. Prefer the design with fewer parts. If it is far from the current code or would be hard to undo, [compare it with a design made independently](engineering.md#generate-and-compare-designs).

Show the caller the page, the code you would leave out, each change that a user or another system would notice, and a rough number of PRs. Change no production code until the caller approves. The approval also lets you merge the work that follows from the page, unless the caller or the repository's rules say otherwise.

After that, the caller hears from you when the design turns out to be wrong, or when a change would affect users or other systems in a way they haven't approved. Continue with everything that doesn't depend on the answer. A caller who is about to leave for the night should first get your open questions and any permission prompts the workers will meet.

## Record what the system does today

Before anyone edits the code, you need a command that shows whether users and other systems still get the same results. For the shop, that could be a script, `make replay`, that runs 500 saved orders through checkout and refunds and compares every total with the original. The existing tests may already cover much of this. Change one tax rate on purpose and see that the command fails, because a comparison that can't fail tells you nothing.

## Give each worker an area to own

Divide the code into areas that can change independently, and give each area to one worker, who reads it, decides what to change and carries the changes through to merged PRs. The worker who reads all of checkout sees that the tax rule, a rounding helper and three odd tests are one problem, and fixes them in one PR. If you hand those out as separate findings to be reported, fixed and confirmed by different workers, most of the time goes to waiting. When two areas share an interface, have one worker merge it before the others build on it.

Start as many workers as there are independent areas, up to the number whose builds the machine can run. A job that takes less time to do than to explain is yours. [Starting a worker](roles.md#start-an-unattended-worker-on-each-harness) covers each harness.

A good brief gives the worker the goal, the reason for it, the limits and a way to check the result:

> You own `src/checkout`, from reading it to merged PRs. Make it match the design in `/path/to/design.md`. Checkout should ask the pricing module for tax, because checkout and billing each have a copy of the rule and the copies disagree. Totals, receipts and saved orders have to stay the same, and `make replay` compares them with the original. Fix anything else that matters while you're there, in as few PRs as a reviewer can comfortably follow. Message me before you change something `src/billing` imports. Another worker will check the refund change before it merges, because it moves money. Time matters, so do other work while a slow test runs. When you're done, tell me what changed, how you know it works and what you left alone.

## Check the risky changes twice

The worker who makes a change runs the repository's required checks and the comparison with the original, and reads the whole diff. Most internal changes need nothing more, unless the repository requires a review.

Have someone else check a change that touches saved data, money, security, concurrency, a public contract or anything a user sees. Do the same when a PR deletes or rewrites tests, since the suite still passes after it loses the one assertion that would have caught a bug. The second check can be a [`factory review`](local.md) or a worker who didn't write the change, and it goes better if you say what worries you. Once its findings are fixed, check the fixes and merge.

Merge each PR when it's ready, before other work conflicts with it. If one check takes an hour, run it on several finished PRs merged together. Where merging publishes the product, as it does for many websites, run that check before the merge.

## Find out what the workers are waiting for

If half the workers are idle, look at what they're waiting for before you start another. It's often one slow test that every PR runs, or a machine with no memory left. Workers can't see much of the machine from inside a worktree, so tell them what applies:

- Tests that need the same simulator, port or shared setting take turns through one lock file, at the same path for every worker and for any other swarm on the machine. Other builds can run together while there is processor time, memory and disk space for them. Heavy swapping means the memory has run out, even if the system reports some free.
- Each worker deletes the simulators and build folders it created once it has finished with them.
- A clean-up job on the machine may delete installed dependencies from a worktree that looks idle. Installing them again is enough.
- Workers stop only the processes they started, by process ID. They write out the full path of anything they delete, because some hosts block a delete command that contains a variable.
- A laptop left to run overnight has to be plugged in and kept awake.

Keep one file of notes outside the checkout, in a folder that isn't cleared when the session ends. Write down the approved design, who owns each area, the decisions you've made with their reasons, and what's left. A new session should be able to continue from that file alone.

## Finish

When every area is merged, give the finished code, the design and the [four conditions](#know-when-to-stop) to a reviewer who hasn't worked on the swarm. Use the most capable model you have, from another vendor if you can, and ask for every problem that matters. Fix the ones that hold up, check those fixes and stop. If the reviewer shows that the design itself is wrong, take the evidence to the caller rather than starting again.

Then report to the caller. Say what a maintainer will find different, which behavior changed, what you decided on the caller's behalf, what you left alone and why, and what you couldn't check.
