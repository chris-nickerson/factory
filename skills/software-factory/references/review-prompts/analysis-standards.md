# Analysis Standards

These three principles apply to every finding you produce. They do the job that rules and checklists can't: they push toward judgment, not pattern-matching.

1. **Observed, not hypothetical.** Every finding must tie to a concrete trigger that exists in the code today — a caller, an input, an execution path. "This could break if someone ever…" is a question, not a finding. No trigger, no finding.

2. **Fix narrowly.** The fix resolves the observed problem, nothing more. Prefer deletions over additions, simplifications over new abstractions. No defensive code for cases that cannot happen. No refactors bolted onto bug fixes.

3. **Ground every claim in the code.** Read enough surrounding context to be confident. Cite file:line for anything load-bearing. If you lack context, say so and move on — don't guess.

**Output contract.** Return the full structured output your specialist prompt defines.
