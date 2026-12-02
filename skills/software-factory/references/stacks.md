# Deliver a stack of pull requests

Use a stack when each change needs its predecessor and reviewers should review each increment on its own. For a status request, inspect the stack once. For a build or babysit request, carry it through the requested review state. Landing needs the user's authority for the PRs being merged. Keep any named human-owned PR at its requested stopping point.

## Establish the chain

Read the repository, target branch and PR order from the request and the forge. For each PR, record its head repository, branch and commit, its base repository, branch and commit, and its open or merged state. The bottom PR targets the integration branch, and each child targets its parent's head branch. In a local checkout, fetch those refs and compare their tips with the forge. For a linear stack, check that the head includes the intended base:

```sh
git merge-base --is-ancestor BASE_SHA HEAD_SHA
```

Inspect the parent-to-child diff to see exactly what reviewers receive. Resolve a missing link, unexpected base or diverged tip before acting on it. On GitHub, this gives the branch and check summary:

```sh
gh pr view NUMBER --json url,state,headRefName,headRefOid,baseRefName,baseRefOid,reviewDecision,mergeStateStatus,statusCheckRollup
```

Also inspect required checks, the revision each approval or review covered, open review threads and any required queue. Treat pending or unknown forge state as unresolved. A PR's history can show a check from its previous head.

## Build or repair the stack

1. Give each change a worktree and compare it with its immediate parent. Choose the [implementation workflow](../SKILL.md#choose-how-to-implement-a-change) for each change. Run each change's independent review and behavioral check at its exact base and head. While building, push and open each requested PR against its intended base, and read back each published link. The coordinator owns base changes.
2. Work on the lowest PR whose failure holds up the others. Trace a failed check or review finding to the change that introduced it, fix it on the owning branch, and publish within the requested scope. Batch related repairs. Keep unaffected work going where dependencies permit. Apply any requested round limit across the agreed scope.
3. When a parent moves, fetch and reconcile the child with its moved parent. For a rewritten parent, replay only the child's commits from the previous parent tip. Inspect the resulting diff for lost child changes or duplicated parent changes. Check for concurrent pushes before updating a remote branch. Refresh behavioral evidence and independent review for the changed base and head, and recheck the forge. Repeat bottom-up.
4. For a review-ready handoff, list the PRs bottom-up with their actual bases, head commits, behavioral evidence, checks and remaining human decisions. End here when the user wants to land the stack themselves.

## Land the verified prefix

The verified prefix is the run of consecutive PRs, starting at the lowest unmerged one, that have the required evidence and approvals. A passing PR above a gap cannot land across it. For a request to land just the verified prefix, this pass ends at the first gap. For an end-to-end request, repair in-scope failures and continue to the requested endpoint or a decision that needs the user.

Before each merge, read the current base and head again and bind the merge to the reviewed head with the forge's expected-head option when it has one. Confirm the PR targets the intended integration branch. Use the project's ordinary protected merge or queue. Arm merge-when-ready, when requested, only on the current bottom PR. Wait for the forge to confirm the merge, then fetch the integration branch and confirm it contains the reported merge commit. A PR admitted to a queue is still in flight.

Read the next PR again. After a squash merge, a child's branch can still hold its old parent commits. Compare against the saved parent tip, reconcile the child's own patch with the integration tip, and retarget the child if needed. Re-establish checks, approvals and evidence against the resulting base and head before continuing. If a merge races with another publisher, inspect the actual refs and forge state before retrying. Report what landed, the lowest remaining PR and the specific evidence or authority it needs.
