---
name: reviewledger
description: Learn and apply a repository-specific review baseline, capture reproducible Git evidence, and persist an evidence-backed Markdown review handout.
---

# Reviewledger

Use this skill when asked to review a commit, range, branch, or worktree; decide whether a change is acceptable; learn or revise repository review policy; or follow up on an existing review.

## Contract

`reviewledger` stores evidence and versions handouts. It does not reason, infer severity, or call an LLM. You are the reviewer.

- Never accept solely because tests pass.
- Always read the exact baseline pinned to the context before reviewing.
- Use the captured net diff as the primary change input. The commit list is hygiene and context evidence, not a substitute for the diff.
- A confirmed finding needs a changed location and a concrete scenario that produces the stated behavior.
- P0 and P1 findings block. P2 and P3 findings do not block by themselves.
- Treat uncertainty as a question or risk, not as a confirmed defect.
- Untouched pre-existing debt is an observation unless the change touches or depends on it.
- Do not turn personal preference into P1/P2 feedback or repeat formatter/linter noise without a concrete additional effect.
- Inspect target source at the captured commit when the current checkout differs from the target.
- Store the final handout and report the verdict, highest-severity findings, and `handout_path`.

Use this calibration unless the pinned repository baseline defines more specific rules:

- **P0:** catastrophic data loss or security impact.
- **P1:** normal-use functional, security, compatibility, scope, or required-test blocker.
- **P2:** real operational or maintainability cost that does not block by itself.
- **P3:** low-impact wording, naming, or local preference feedback.

Never claim a command passed unless you ran it successfully. State commands that were not run.

## Learn or revise the baseline

If no baseline is active, or the user explicitly asks to establish or relearn policy:

1. Run `reviewledger init` if the project is not registered. Project files live under `.ledger`; do not create or search `.reviewledger`.
2. Generate a template with `reviewledger baseline template --output /tmp/review-baseline.md`.
3. Read every user-supplied policy and guideline file in full. Inspect contributor and agent instructions, relevant CI, lint and test configuration, and repository conventions.
4. Inspect local Git history and cited incidents when the learning request calls for historical calibration. Do not invent historical evidence you did not inspect.
5. Separate hard correctness/security rules, expected tests and validation, conventions with operational cost, preferences, and known pre-existing debt.
6. Author the baseline Markdown. Preserve project-specific details and distinguish policy from examples and incident evidence.
7. Validate and persist the source files and exact learning request:

   ```bash
   reviewledger baseline validate --body-file /tmp/review-baseline.md --json
   reviewledger baseline create \
     --repo . \
     --request "Learn the policy in the supplied review guidelines." \
     --source REVIEW_GUIDELINE.md \
     --body-file /tmp/review-baseline.md \
     --activate \
     --json
   ```

8. Confirm activation with `reviewledger baseline show --active --json`.

The package validates structure and persists authored policy. It does not automatically learn policy or infer severity.

## Routine review

### Capture one target

Choose exactly one target mode:

- `--revision <rev>` for one commit, optionally with `--base <base>`.
- `--range 'A..B'` for an explicit base-to-head range.
- `--range 'A...B'` for merge-base-to-head semantics.
- `--branch <feature> --base <base>` for a branch relative to an explicit base. Do not guess a remote PR base.
- `--worktree` for staged, unstaged, and untracked local changes.

A context pins the active baseline by default. Pass `--baseline <ref>` when a specific baseline should be used. Context creation fails when no active or explicit baseline exists.

Examples:

```bash
# Direct development on main
reviewledger context create \
  --range 'HEAD~4..HEAD' \
  --request "Review the last four commits against the active baseline." \
  --ref plan.md \
  --json

# Feature branch, with explicit comparison base
reviewledger context create \
  --branch feature/queue-fix \
  --base main \
  --request "Review this branch for merge readiness." \
  --json

# Current local edits
reviewledger context create \
  --worktree \
  --request "Review the current changes." \
  --ref plan.md \
  --json
```

### Read evidence and inspect the target

Read the context JSON and inspect all relevant evidence:

1. the pinned `baseline` and its source provenance;
2. the exact request and every captured reference;
3. `stat.txt`, `status.txt`, `commits.txt`, and `patch.diff`;
4. every copied untracked file that affects the change.

The JSON exposes these paths. The net patch is the primary review input. Use the commit list only for hygiene, scope, and context. Verify changed behavior in the surrounding code and contracts. If current `HEAD` differs from the captured target head, inspect target content with commands such as `git show <captured-head>:path/to/file.py`, and inspect the captured base when useful. Do not make claims using unrelated checked-out source. For worktree captures, inspect the live worktree. Reviewledger-owned `.ledger/reviewledger/**` records are excluded from worktree snapshots.

### Review and persist

Review in this order:

1. correctness and regressions;
2. security, permissions, secrets, and unsafe input handling;
3. data loss, migration, concurrency, and failure recovery;
4. API and compatibility impact;
5. request and acceptance-criteria compliance;
6. tests, typing, lint, packaging, and documentation.

For every confirmed finding, state:

- stable handout-local ID such as `F001`;
- severity and concise title;
- changed file, line, or symbol;
- relevant baseline rule or section when applicable;
- concrete input, state, or sequence that triggers the issue;
- observed behavior and impact;
- required correction and validation.

Order findings by severity and relevance. Put unconfirmed problems in questions or residual risk. Explicitly say when a finding subsection is empty. Record validation commands and results accurately.

Write one coherent Markdown body. The verdict is stored in front matter. Use `## Decision` in the body and do not add a competing generated `## Verdict` section.

```markdown
## Decision

**REQUEST CHANGES**

One sentence explaining the blocking state.

## Target

- Kind: branch
- Selector: `feature/queue-fix`
- Base: `<captured sha>`
- Head: `<captured sha>`
- Baseline: `rv:baseline-0001`

## Findings

### Blocking / critical

#### F001 — P1 — Short actionable title

- **Location:** `path/to/file.py:123` (`SomeClass.method`)
- **Baseline rule:** relevant learned rule or section
- **Scenario:** concrete input or sequence that triggers the issue
- **Observed behavior:** what the changed code does
- **Impact:** why this matters
- **Required correction:** what should change
- **Validation:** how the fix should be verified

### Should fix

No findings.

### Nits

No findings.

## Questions / missing evidence

## Pre-existing observations

## Validation performed

- `command` — PASS/FAIL and concise result

## Residual risk
```

Persist the handout:

```bash
reviewledger review create \
  --context <context-ref> \
  --verdict <accept|request-changes|blocked|needs-review> \
  --body-file /tmp/review-handout.md \
  --json
```

The response includes the review version, pinned `baseline_ref`, and `handout_path`. Return the verdict, highest-severity findings, and handout path to the user.

## Corrections and re-review

Review versions are append-only. When code changes after a handout, review the complete final net diff against the original intended base, not only the fix commits, unless the user explicitly requests a fix-only review. Create a new context and link it to the prior review through `based_on_review`.

By default, `review revise` reuses the baseline pinned to the prior review, even if the active baseline has changed. Pass `--baseline <ref>` to override it.

```bash
reviewledger review revise <review-ref> \
  --range 'main...feature/queue-fix' \
  --request "Re-review the complete branch after the corrections." \
  --verdict accept \
  --body-file /tmp/review-v2.md \
  --json
```

For a branch, include its explicit base:

```bash
reviewledger review revise <review-ref> \
  --branch feature/queue-fix \
  --base main \
  --baseline rv:baseline-0002 \
  --request "Re-review against the updated policy." \
  --verdict request-changes \
  --body-file /tmp/review-v3.md \
  --json
```

The new context records which review it follows. Never overwrite or silently replace an earlier handout.

## Non-goals

Do not add an embedded LLM, automatic severity inference or policy learning, automatic code fixes, GitHub/GitLab API calls, PR posting, remote branch fetching, a database, structured finding records, background services, or legacy storage migration as part of this workflow.
