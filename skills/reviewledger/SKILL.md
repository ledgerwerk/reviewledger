---
name: reviewledger
description: Review a Git revision or uncommitted file changes, compare them with the user's request and reference files, and persist an acceptance decision as a versioned reviewledger document.
---

# Reviewledger

Use this skill when the user asks to review a PR/commit hash, decide whether a
change can be accepted, compare current file changes with a plan, or revisit an
existing review with additional points.

## Contract

`reviewledger` stores review evidence; it does not perform the reasoning. You are
the reviewer. Always inspect the repository and stored context, run applicable
validation, and then persist the review document.

A verdict of `accept` means there is no known blocking correctness, security,
data-loss, compatibility, test, or plan-compliance issue. Do not use `accept`
merely because tests pass. Use `request-changes` when an actionable blocker
exists, `blocked` when required evidence cannot be obtained, and `needs-review`
when the decision requires unresolved specialist judgment.

## First review

1. Work from the repository root. Run `reviewledger init` only when the project
   has no reviewledger registration.
2. Preserve the user's exact request. Ingest every named reference file.
3. Capture the target before analysis:

   ```bash
   reviewledger context create \
     --revision <hash-or-ref> \
     --request "<exact user request>" \
     --ref <reference-file> \
     --json
   ```

   For a multi-commit PR, add `--base <base-commit>` when the base is known.
   For staged, unstaged, and untracked local changes, replace `--revision` with
   `--worktree`.
4. Read the returned request, references, patch, status, and untracked-file paths.
   Also inspect the live repository around every changed area. A patch alone is
   not enough context for nontrivial code.
5. Determine intended behavior from the user request and references. For a plan,
   map each required item to implementation and validation evidence.
6. Review in this order:
   - correctness and regressions;
   - security, permissions, secrets, and unsafe input handling;
   - data loss, migration, concurrency, and failure recovery;
   - API and compatibility impact;
   - plan or acceptance-criteria compliance;
   - tests, typing, lint, packaging, and documentation.
7. Run the most relevant available tests and static checks. Record commands,
   results, and anything not run.
8. Write a Markdown body with these sections:

   ```markdown
   ## Decision
   State whether the change can be accepted and why.

   ## Plan compliance
   Map each requested or planned item to evidence, partial evidence, or a gap.

   ## Findings
   List findings from highest to lowest severity. For each finding include the
   affected file/line or symbol, evidence, impact, and required remediation.
   Write "No blocking findings" when appropriate.

   ## Validation
   List commands run and their results.

   ## Residual risks
   State untested paths, assumptions, or follow-up work.
   ```

9. Persist the result:

   ```bash
   reviewledger review create \
     --context <context-ref> \
     --verdict <accept|request-changes|blocked|needs-review> \
     --body-file <review-body.md> \
     --json
   ```

10. Tell the user the verdict, the highest-severity findings, and the generated
    review document path.

## Follow-up points

When the user adds review points for an existing review, create a new version;
do not overwrite the previous document:

```bash
reviewledger review revise <review-ref> \
  --request "<exact follow-up request>" \
  --ref <new-or-reused-reference> \
  --verdict <verdict> \
  --body-file <review-body.md> \
  --json
```

This reuses the prior immutable change snapshot. Add `--worktree` or
`--revision <ref>` only when the target changes must be captured again.

## Review discipline

- Findings are the primary output. Keep summaries subordinate to evidence.
- Cite concrete files, lines, symbols, tests, and plan clauses.
- Distinguish a confirmed defect from a risk or missing evidence.
- Never claim a command passed unless it was executed successfully.
- Never silently omit an unreadable reference or an uncaptured untracked file.
- Preserve earlier review versions even when the verdict changes.
