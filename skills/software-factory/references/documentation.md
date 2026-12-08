# Write and maintain documentation

This guide covers documentation, agent instructions, pull requests, walkthroughs, CLI text and code comments. Write for a capable reader who missed the conversation, and lead with what that reader can do or what result to expect.

## Write in Factory's voice

<a id="write-in-plain-technical-english"></a>

Write everything in [Factory's voice](voice.md). In the README, use the first person when you say why Factory exists or what you want it to become. In a procedure, speak to the person doing the work. Give each thing one name, use the names the reader sees in code, commands and output, and write headings that answer a reader's question.

| Reader's task | What to write |
| --- | --- |
| Get started | Explain what the project does, give the prerequisites and walk through a working example. |
| Complete a procedure | State when to use it, who acts, where to run commands and how to recognize success or recover from failure. |
| Look up a fact | Give the exact flag, default, state or constraint. Link to the source that owns it. |
| Understand a design | Explain what the parts do, why they work that way and where the guarantees end. |
| Follow agent instructions | Put discovery terms in the skill description. In the loaded instructions, state the trigger, action, allowed side effects and stopping point. Link to detailed mechanics. Give an example where nearby requests lead to different decisions. |
| Recover from an error | Say what failed, what the reader can safely do next and where details are available. Check whether callers depend on the exact output. |

For pull request descriptions, start from the [PR writing guide](pr-descriptions.md).

## Explain how something works

Start with the smallest situation in which the reader needs the idea, such as one retry, one message or one row, and show where the simple approach runs out before you introduce the mechanism that fixes it. Carry that one example through, and when a failure or a trade-off matters, change one condition and follow the example again. [Factory's voice](voice.md) describes how to write it. In a walkthrough, ask the reader to predict one outcome from the mechanism you just explained, then show the result and its cause.

## Factory terms

| Term | Meaning |
| --- | --- |
| Contract | The claims and checks saved by `factory start`. A frozen contract keeps the same checks across revisions. |
| Subject | The fingerprint of the workspace a result belongs to. In a Git checkout, the fingerprint covers `HEAD`, the index, tracked working files and untracked files that Git doesn't ignore. |
| Stale result | A result for a different subject. Refresh a stale check with `factory check RUN_ID` and a stale review with `factory review RUN_ID`. |
| Checkpoint | The checked Git commit for a simplification round. A round that makes no edits can reuse the existing commit. |
| Receipt | A saved record of an operation, such as a model turn, check, review or publication. |
| Role | A job Factory gives to a separate model session: `reviewer`, `simplifier`, `consensus-a` or `consensus-b`. |
| Harness | The agent CLI that runs a model session, such as Codex, Claude Code or Devin. The host is the harness whose session called Factory. |
| Reduced assurance | A statement that a result is worth less than the default, such as a review by the same vendor as the author. |

Keep working files, the Git index and a committed tree apart in your writing. A change can be in one and missing from another.

## Examples from Factory

| Before | After |
| --- | --- |
| “The second `check` makes a new observation, and this time it fails.” | “Run `./factory check "$run"` to check the current file. In this example, the new check fails because the file now says `pending`.” |
| “For the requested push-each-round procedure, select the actual work-branch remote.” | “If the user asks to push each round, pass `--push REMOTE` with the work branch's remote.” |
| “Read repository evidence and command candidates without executing project code” | “Find repository instructions, skills, and suggested commands without running project code” |

## Keep facts in one place

Keep each fact in one source. When the code or `--help` already gives a default or lists the flags, point readers there. Leave counts, timings and other details of a single run out of maintained docs, because they go stale quickly.

## Review comments in the diff

Read each changed comment, docstring and suppression beside the code it describes, along with the comments next to the changed lines. Keep a comment only when it is one of these:

- License and legal notices.
- Documentation of a public contract, including inputs, outputs, errors and side effects.
- An explanation of behavior forced by something the project can't change, such as a dependency, platform, vendor or protocol, or a promise to records and installs that earlier releases already wrote.
- A link to an issue or specification that explains a constraint the code can't express.

Delete the rest: narration of what the next line does, change history, banners and commented-out code. When you can't tell whether a comment qualifies, read the code it describes and follow any workaround to its cause, as described below. Delete the comment only if you still can't tell.

When a comment explains a surprise in code the project owns, fix the surprise instead. Make the code say it with a clearer name, an extracted function, a type or an enforced check, then delete the comment. If a comment says two values must always agree, derive one from the other or enforce the invariant at the write boundary. When the reshaping falls outside the task's scope, keep the shortest explanation a maintainer needs to avoid the wrong change, and report the symbol as a follow-up.

Words such as "important", "do not remove" and "too risky" are claims to check. Verify a justification against the current code or remove it, and don't shorten a justification you couldn't verify.

When a comment describes a workaround, follow the workaround to its cause. For a dependency or platform constraint, verify the affected version and behavior against the pinned source, an upstream issue or a reproduction, and keep the reason near the affected call. When Factory or the target project owns the cause, fix it within the task's scope. When the cause is outside scope, keep any explanation still needed for safe maintenance and report what remains.

For a lint or type-check suppression, identify the exact diagnostic and run the checker with the suppression removed. Fix a genuine defect. When the rule protects correctness or safety, change the code instead of keeping the suppression. When the checker rejects a valid case, keep the narrowest justified exception.

## Change documentation with the code

In the same change, update or remove any documentation that the code change makes false. Edit the existing explanation instead of appending an update. Reread the whole document and delete anything that doesn't help the reader.

## Review a writing change

1. Read the changed text with the issue closed, and check that a new reader can find the next action, its conditions and its expected result.
2. Trace changed strings to their consumers. Preserve protocol lines, pinned prompts, fixtures, license text and exact output that callers rely on. Keep existing public links and anchors usable.
3. Make claims readers can check. Run changed examples as written, verify the links and run any repository test for links or examples. Exercise changed procedures, help and diagnostics through their entry points. For routing, check a neighboring request with a different correct outcome. Compare what the host loaded and what the agent attempted.
4. [Review the changed comments and docstrings](#review-comments-in-the-diff) beside the code.

Sentence-length and terminology reports can find passages worth reading. Judge the result by whether readers can complete the task and preserve the contract.

When adding workflow guidance, put the trigger and the expected action at the step where the agent needs them. Keep tool instructions in the reference. Exercise the workflow with a representative request that leaves the new instruction unstated. Observe what the agent does or tells the caller at that step. Include a neighboring case where taking that action would be inappropriate. [Choose model evidence](local.md#when-a-model-controls-the-outcome).

## Record the reason for a change

Explain why you made a change in the commit message and PR description. A reader finds that history with `git log`, `git blame` and the PR. When a mistake keeps happening, add a test or check that catches it.

Keep the trail of a long run in Factory's run records, outside the checkout. Leave decision folders, notes files, dated reports, work diaries and agent changelogs out of the repository.
