---
name: reviewledger
description: Learn and apply a repository-specific review baseline, capture reproducible Git evidence, verify change goals, and persist an evidence-backed Markdown handout.
---

# Reviewledger

Use this skill to review a commit, range, branch, or worktree; assess whether a change fulfills its goal; learn or revise repository review policy; or follow up on a prior review.

## Contract

`reviewledger` stores target evidence, provenance, and append-only handouts. It does not reason, infer severity, or learn policy. You are responsible for the review.

- Read the exact baseline and goal pinned to the context before reviewing.
- Read the captured net diff as the primary change input. Commit messages are context, not a substitute.
- A confirmed finding needs a changed-code location and a concrete scenario that produces the behavior.
- P0 and P1 findings block. P2 and P3 findings do not block by themselves.
- Treat uncertainty as a question or residual risk, not a confirmed defect.
- Do not treat Taskledger `done` as proof that an item is implemented. Verify the behavior and evidence independently.
- Review task compliance and general code quality as separate questions. A task-compliant change can still have independent defects.
- Do not assume compatibility with development-only formats or unpublished local data unless the goal or accepted policy requires it.
- Never claim a command passed unless you ran it successfully. State checks that were not run.
- Persist the final handout and report the verdict, task coverage, highest-severity findings, and `handout_path`.

Use the pinned baseline's severity and scope rules. If it does not define calibration, use:

- **P0:** catastrophic data loss or security impact.
- **P1:** normal-use functional, security, compatibility, scope, or required-test blocker.
- **P2:** concrete operational or maintainability cost that does not block by itself.
- **P3:** low-impact wording, naming, or local preference feedback.

## Review workflow

### 1. Resolve the target first

Choose exactly one target mode and resolve its immutable base and head before learning a baseline or creating a review context:

- `--revision <rev>` for one commit. Its base defaults to its first parent.
- `--range 'A..B'` for the explicit base-to-head range.
- `--range 'A...B'` for merge-base-to-head semantics.
- `--branch <feature> --base <base>` for a branch relative to an explicit base. Do not guess a remote pull-request base.
- `--worktree` for staged, unstaged, and untracked local changes. Its base is the captured current `HEAD`.

Resolve the relevant commit SHAs with Git and keep them for provenance. For a revision without a parent, the target commit itself is the only available source revision.

Initialize the project if needed:

```bash
reviewledger init --repo . --json
```

Configuration belongs in `.ledger/reviewledger`; durable data defaults to Ledgercore's external store. Do not create or search `.reviewledger`, and do not write routine Reviewledger records into the source repository.

### 2. Learn the baseline from the target base when needed

If there is no active baseline, or policy learning is explicitly requested, learn the baseline after resolving the target. For a committed target, tracked policy sources must be read from its resolved base commit, not target `HEAD`:

```bash
reviewledger baseline template --output /tmp/review-baseline.md
reviewledger baseline create \
  --repo . \
  --request "Learn the repository review policy." \
  --source REVIEW_GUIDELINE.md \
  --source-revision <target-base-sha> \
  --body-file /tmp/review-baseline.md \
  --activate \
  --json
```

Read supplied policy and guideline files in full. Inspect contributor and agent instructions, relevant CI, lint and test configuration, repository conventions, and cited history when requested. A user-supplied policy document outside the target can be passed as `--source`; Reviewledger will retain an immutable snapshot when Git cannot represent it.

If the user explicitly chooses policy from target `HEAD`, pass that revision and state this exception in the handout. Never silently learn policy from the target being reviewed. Validate the baseline before recording it:

```bash
reviewledger baseline validate --body-file /tmp/review-baseline.md --json
reviewledger baseline show --active --repo . --json
```

The baseline's compatibility section is authoritative. Do not invent a migration requirement for a development-only format.

### 3. Resolve the goal explicitly

Choose one goal source when creating a context:

- `--task active` or `--task <task-ref>` uses Taskledger. Taskledger is optional; if it is unavailable, report the limitation instead of reading its files directly.
- Taskledger defaults to the accepted plan. Use `--plan-version <n>` or `--use-latest-plan` only when explicitly required, and report the selected plan provenance.
- `--goal "..."` or `--goal-file <path>` supplies a standalone goal.
- `--generic` explicitly records that task compliance is not being evaluated.

Keep `--request` as optional review-focus text. It is not a substitute for the goal, accepted plan, acceptance criteria, or todo list. Do not silently downgrade an unavailable task goal to generic mode.

Create the context only after a baseline is active or explicitly selected. Example for a Taskledger task:

```bash
reviewledger context create \
  --repo . \
  --range 'main...feature/queue-fix' \
  --task active \
  --request "Review the full branch for merge readiness." \
  --ref plan.md \
  --json
```

For an intentional generic review, pass `--generic`. For an inline goal, pass `--goal "..."`. Context creation pins the selected target, baseline, goal, criteria, plan provenance, todo claims, and reference descriptors. It exposes derived evidence paths and the default baseline source revision.

### 4. Inspect pinned inputs and derived evidence

Read `reviewledger context show <context-ref> --repo . --json` and inspect:

1. the full pinned baseline and its source provenance;
2. the exact request and normalized goal;
3. the Taskledger task, selected accepted plan, criteria, plan hash, and todo claims when present;
4. the captured target base and head;
5. every supplied reference and its Git descriptor or snapshot;
6. the derived `patch`, `status`, `stat`, and `commits` evidence paths.

The net patch is the primary change input. Use the commit list for scope, hygiene, and history context only. Verify each criterion against the implementation and tests. When the current checkout differs from the pinned target, inspect source at the target commit with commands such as `git show <captured-head>:path/to/file.py`. For a worktree target, inspect the captured worktree snapshot rather than assuming later checkout state is identical. Reviewledger-owned configuration and records are not product changes.

### 5. Verify goal coverage, then perform independent review

For every acceptance criterion, record a status and concrete evidence. Use `satisfied`, `not satisfied`, `blocked`, or `not applicable` with a reason. Check that expected outputs and required tests exist and that claimed validation actually ran.

For each Taskledger todo, distinguish the stored claim from your assessment. A todo marked `done` can still be unsatisfied. Inspect the relevant implementation and tests, and record file, symbol, test, or command evidence. Do not modify Taskledger as part of the review.

After goal verification, review the complete net diff independently for correctness, regressions, security, permissions, data integrity, compatibility required by policy, concurrency, failure recovery, maintainability, tests, packaging, and documentation. Do this even when every criterion is satisfied. Do not let the goal narrow the general code review.

### 6. Write and persist the handout

When a goal exists, include goal verification before general findings and use all of these sections:

```markdown
## Decision

## Target

## Goal

## Goal coverage

## Tasklist verification

## Independent general review

## Findings

## Questions / missing evidence

## Pre-existing observations

## Validation performed

## Residual risk
```

In `## Goal`, identify the source, task, accepted plan version and hash, goal, and criteria as applicable. In `## Goal coverage`, list each criterion, whether it is mandatory, its assessment, and evidence. In `## Tasklist verification`, show each todo's stored claim, independent assessment, and evidence. Say explicitly when no Taskledger todo list applies. Keep `## Independent general review` distinct from task compliance.

Use this table shape:

```markdown
## Goal coverage

| Criterion | Mandatory | Assessment | Evidence               |
| --------- | --------- | ---------- | ---------------------- |
| AC-1 ...  | yes       | satisfied  | `file.py:42`, `test_x` |

## Tasklist verification

| Todo       | Claimed | Review assessment | Evidence            |
| ---------- | ------- | ----------------- | ------------------- |
| todo-1 ... | done    | satisfied         | `file.py`, `test_x` |
```

For an intentional generic review, the handout must say exactly:

> No task/goal contract was supplied. This is a generic code-quality/correctness review; requirement fulfillment was not evaluated.

Use the same `## Goal` section for this disclaimer. Do not imply task fulfillment was assessed.

For each confirmed finding, state a stable handout-local ID, severity, concise title, changed location, applicable baseline rule, concrete triggering scenario, observed behavior and impact, required correction, and validation. Separate blocking findings, should-fix findings, and nits. Explicitly say when a subsection is empty. Put uncertainty under questions or residual risk.

Use `## Decision` in the body. The verdict is stored in front matter, so do not add a competing generated `## Verdict` section. Record validation commands and results accurately. Then persist the Markdown body:

```bash
reviewledger review create \
  --repo . \
  --context <context-ref> \
  --verdict <accept|request-changes|blocked|needs-review> \
  --body-file /tmp/review-handout.md \
  --json
```

Handouts and durable review data are stored externally by default. The command returns the review version, pinned baseline, and `handout_path`. Report that path and task coverage to the user.

### 7. Re-review without losing provenance

Review versions are append-only. A re-review must examine the complete final net diff against the intended original base unless the user explicitly requests a narrower scope. By default, `review revise` pins the previous review's baseline and goal plan even if the active baseline or Taskledger plan changed. Override them only when explicitly requested, and state the override in the handout.

```bash
reviewledger review revise <review-ref> \
  --range 'main...feature/queue-fix' \
  --request "Re-review the complete branch after the corrections." \
  --verdict accept \
  --body-file /tmp/review-v2.md \
  --json
```

For a branch, include its explicit base. Never overwrite or silently replace an earlier handout.
