# Write a pull request description

Write for a teammate who knows the product but not this code, the ticket or the conversation. They may read it just before a standup. What would they need to explain the change to their team, review it today, or understand the decision six months from now?

Read the request, the final diff against the intended base, the check results and any existing description. Follow the repository’s template and writing conventions. When updating a body, preserve human notes, checklists and sections owned by other tools. If the repo defines an editable block, draft its contents separately. To apply the edit, insert that text between the markers in a fresh copy of the current body. Verify that all bytes outside the block match the original, including trailing newlines.

**Lead with the consequence.** Name who encountered the problem and under what conditions. Say what happens now. Explain the reason for a design choice when the diff alone cannot show it. For internal work, name the developer or system that benefits. Put any required action or breaking change near the top. A small change can fit in one paragraph.

**Open with a summary a newcomer could repeat.** After the line that names the problem, write one short paragraph in plain words. Say what people could do before, what is true now, which cases the change covers and which it leaves out. If a later change finishes the work, say so. A reader who knows the product but not the code should be able to repeat it to their team in their own words. If the repository template keeps the first screen short, keep its shape and put this paragraph straight after the first line.

**Use ordinary engineering language.** Follow the [Factory writing guide](documentation.md#write-in-plain-technical-english). Replace “hardens the export path” with the behavior a reader could observe. Name things by what people see, such as a picker, a run or a shared chat, before you name a function or a flag. Don't use a term you made up during the work. Replace abstract nouns such as “authority”, “admission” or “boundary” with who can do what. If the reader needs a project term, explain it the first time you use it.

**Give a rule a cast.** When the change is about who can do what, tell one short story with named people. Keep the same names through the description. In this fictional PR, the first draft used the author's shorthand:

| Before | After |
| --- | --- |
| “Save and run paths now check filter choices against the actor and the exact saved location.” | “When someone adds a filter to a dashboard, the server checks that they can read the data it uses. Priya saves a filter on her Sales chart. Sam can open the dashboard but can't read that data. Sam still sees Priya's chart, filtered, but he can't copy her filter to his own chart.” |

**Say where the PR fits.** When the PR is one of several for the same ticket or plan, list them in a short table: what each one does and whether it is merged, open or not started. Say what this PR leaves to a later one. If the PR is built on another open PR, say which commits to review.

**List every change as a behavior.** Group the change list by what a person notices, such as permissions, runs or chat. Include changes beyond the headline, so a reader can answer “what else does this change?” Write “a trigger run checks the person who started it”, not “keep the submitting actor distinct from the session owner”.

**Say what is still open.** Name known gaps, decisions waiting on someone, and checks that haven't run. Say what would have to happen before a flag goes on or a follow-up can start.

**Show how you know.** Give the most relevant observation and link to the evidence when available. Describe the result in product terms (“the exporter wrote five rows”). A test can pass, fail or check that result. Attribute supplied results to the test run. Say “I ran” only for checks you personally performed. Group checks that support the same claim. Say which material cases remain untested.

When the order of events matters, put a short recording beside the claim it supports. Name the action and result so a reviewer can decide whether to play it. Include the tested revision and relevant setup. If the media is in a comment, link directly to that comment from the PR description. Follow the [PR evidence guide](pr-evidence.md) to publish the artifact and check that reviewers can open it.

**Show the same case before and after.** If one sentence explains the cause, use it. When the reader would have to sketch what happened, choose the smallest illustration that explains the result. Hold the input and conditions fixed, use the same labels and units, and end with what a user or caller observes. Use aligned timelines for a deadline, a table for a decision, a short trace for a handoff, or sample input and output for an API contract.

In this fictional PR, the author ran the same export on both revisions:

> Large order exports stopped after the first page, so some orders were missing from the CSV. The exporter now requests each remaining page before it closes the file.
>
> The test served pages of two, two and one order. It recorded each page request and compared the order IDs in the CSV with the five input IDs, including duplicates in the comparison. The fixed export also had one header row.
>
> | Five orders on three pages | Page requests | Orders in the CSV |
> |---|---|---|
> | Before | 1 | 2 of 5 |
> | After | 3 | 5 of 5 |

Read the draft with the ticket closed. Can a reviewer explain the change, the reason and the evidence? When a fresh read-only session is available, give it only the summary paragraph and ask it to explain the change to someone new. Rewrite any part it gets wrong or repeats in your terms instead of its own. Check factual claims against the final diff and evidence, especially claims about what always happens or cannot happen. Cut repeated facts, file inventories and the agent’s work diary. For a body-only request, return the Markdown exactly as it should appear on the PR, without a chat introduction, an enclosing code fence or a closing note.

## Read a full-delivery PR without the chat

Show the delivered path from caller to observed result using the labels from the design discussion. When the design held, one illustration and a link to the evidence for the choice suffice. When the path changed, align the agreed and delivered paths at the point where they diverge. Explain what you learned there, where to see it in the code and what observation justified the departure. Name who owns any open decision and what their answer would change. Use code and evidence links the reviewer can open. Keep private run records and local paths in the internal brief.

Before handoff, give a fresh, authorized read-only session the PR draft and only the code and evidence available to its reviewers. Ask it to trace the caller, explain the consequential choice, point to its implementation and evidence, and identify any decision still open. Fix each place it had to guess. If no fresh reader is available, report that and say which parts you checked yourself. Inspect the published illustration on the forge. Report the result as what a reader could recover from the PR, not as validation by a human reviewer.
