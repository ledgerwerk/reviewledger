---
name: verdictledger
description: Learn and apply a repository-specific review baseline, capture reproducible Git evidence, verify change goals, and persist an evidence-backed Markdown handout.
---

# Verdictledger

Use this skill to review a commit, range, branch, or worktree; assess whether a change fulfills its goal; learn or revise repository review policy; or follow up on a prior review.

## Contract

`verdictledger` stores target evidence, provenance, and append-only handouts. It does not reason, infer severity, or learn policy. You are responsible for the review.

- Read the exact baseline and goal pinned to the context before reviewing.
- Read the captured net diff as the primary change input. Commit messages are context, not a substitute.
- A confirmed finding needs a changed-code location and a concrete scenario that produces the behavior.
- P0 and P1 findings block. P2 and P3 findings do not block by themselves.
- Treat uncertainty as a question or residual risk, not a confirmed defect.
- Do not treat Taskledger `done` as proof that an item is implemented. Verify the behavior and evidence independently.
- Review task compliance and general code quality as separate questions. A task-compliant change can still have independent defects.
- Do not assume compatibility with development-only formats or unpublished local data unless the goal or accepted policy requires it.
- Never claim a command passed unless you ran it successfully. State checks that were not run.
- Persist the final handout and report the verdict, task coverage, highest-severity findings, and delivery handout path.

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
verdictledger init --repo . --json
```

Configuration belongs in `.ledger/verdictledger`; durable data defaults to Ledgercore's external store. Do not create or search `.verdictledger`, and do not write routine Verdictledger records into the source repository.

### 2. Learn the baseline from the target base when needed

If there is no active baseline, or policy learning is explicitly requested, learn the baseline after resolving the target. For a committed target, tracked policy sources must be read from its resolved base commit, not target `HEAD`:

```bash
verdictledger baseline template --output /tmp/review-baseline.md
verdictledger baseline create \
  --repo . \
  --request "Learn the repository review policy." \
  --source REVIEW_GUIDELINE.md \
  --source-revision <target-base-sha> \
  --body-file /tmp/review-baseline.md \
  --activate \
  --json
```

Read supplied policy and guideline files in full. Inspect contributor and agent instructions, relevant CI, lint and test configuration, repository conventions, and cited history when requested. A user-supplied policy document outside the target can be passed as `--source`; Verdictledger will retain an immutable snapshot when Git cannot represent it.

If the user explicitly chooses policy from target `HEAD`, pass that revision and state this exception in the handout. Never silently learn policy from the target being reviewed. Validate the baseline before recording it:

```bash
verdictledger baseline validate --body-file /tmp/review-baseline.md --json
verdictledger baseline show --active --repo . --json
```

The baseline's compatibility section is authoritative. Do not invent a migration requirement for a development-only format.

### 3. Resolve the goal explicitly

Choose one goal source when creating a context:

- `--task active` or `--task <task-ref>` uses Taskledger. Taskledger is optional; if it is unavailable, report the limitation instead of reading its files directly.
- Taskledger defaults to the accepted plan. Use `--plan-version <n>` or `--use-latest-plan` only when explicitly required, and report the selected plan provenance.
- If the user names the task shown by `taskledger view`, run `taskledger view`, extract its explicit task reference, and pass that reference to Verdictledger. The task shown by the view is not necessarily Taskledger's active task. Use `--task active` only when Taskledger actually has an active task.
- `--goal "..."` or `--goal-file <path>` supplies a standalone goal.
- `--generic` explicitly records that task compliance is not being evaluated.

Keep `--request` as optional review-focus text. It is not a substitute for the goal, accepted plan, acceptance criteria, or todo list. Do not silently downgrade an unavailable task goal to generic mode.

Create the context only after a baseline is active or explicitly selected. Example for a Taskledger task:

```bash
verdictledger context create \
  --repo . \
  --range 'main...feature/queue-fix' \
  --task active \
  --request "Review the full branch for merge readiness." \
  --ref plan.md \
  --json
```

For an intentional generic review, pass `--generic`. For an inline goal, pass `--goal "..."`. Context creation pins the selected target, baseline, goal, criteria, plan provenance, todo claims, and reference descriptors. It exposes derived evidence paths and `target_base_revision`, the target's base revision or head fallback, not the baseline policy source.

### 4. Inspect pinned inputs and derived evidence

Read `verdictledger context show <context-ref> --repo . --json` and inspect:

1. the full pinned baseline and its source provenance;
2. the exact request and normalized goal;
3. Task and selected accepted-plan provenance. Treat accepted-plan todo requirements and current Taskledger task-todo claims as separate concepts unless the public API supplies an explicit per-item relationship. The installed API exposes `plan-todo-*` and `todo-*` identifiers separately, plus plan-level `source_plan_id`; do not correlate them by matching text or IDs.
4. the captured target base and head;
5. every supplied reference and its Git descriptor or snapshot;
6. the derived `patch`, `status`, `stat`, and `commits` evidence paths.

The net patch is the primary change input. Use the commit list for scope, hygiene, and history context only. Verify each criterion against the implementation and tests. When the current checkout differs from the pinned target, inspect source at the target commit with commands such as `git show <captured-head>:path/to/file.py`. For a worktree target, inspect the captured worktree snapshot rather than assuming later checkout state is identical. Verdictledger-owned configuration and records are not product changes.

### 5. Verify goal coverage, then perform independent review

For every acceptance criterion, record a status and concrete evidence. Use `satisfied`, `not satisfied`, `blocked`, or `not applicable` with a reason. Check that expected outputs and required tests exist and that claimed validation actually ran.

For each accepted-plan requirement and each current Taskledger task todo, verify behavior and evidence independently. A `done` claim is not proof of implementation. Do not match the two lists by text or ID when Taskledger exposes no explicit per-item relationship.

Before persisting any handout, confirm this completeness gate:

1. `context show` was read.
2. The exact pinned baseline was read.
3. The pinned goal, task, and accepted plan were read.
4. The pinned `patch`, `status`, `stat`, and `commits` evidence was inspected.
5. Every changed file listed by the status evidence was covered.
6. Every mandatory acceptance criterion has an assessment.
7. Every accepted-plan requirement and current Taskledger task claim is assessed or explicitly marked blocked.
8. Requested validation commands were run or explicitly recorded as not run.
9. An independent general review was performed after goal-compliance review.

If any mandatory item is incomplete, use verdict `needs-review` or `blocked`, state that the handout is partial, and do not call the review merge-ready or release-ready in the final response.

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
verdictledger review create \
  --repo . \
  --context <context-ref> \
  --verdict <accept|request-changes|blocked|needs-review> \
  --body-file /tmp/review-handout.md \
  --json
```

Canonical review data is stored on the resolved external Ledgercore mount. A byte-identical Markdown handout is exported to the project root by default. Create, revise, and export JSON use `handout_path` for requested delivery and `record_path` for canonical data. Show, list, and compare include `repository_handout_path`, which is null unless the default root copy exists and matches the canonical record; custom exports are not discovered there. Use `--no-export` for blind runs, `--output` to choose delivery, or `review export <review-ref> --version <n>` to export later.

### 7. Re-review without losing provenance

Review versions are append-only. A re-review must examine the complete final net diff against the intended original base unless the user explicitly requests a narrower scope. By default, `review revise` pins the previous review's baseline and goal plan even if the active baseline or Taskledger plan changed. Override them only when explicitly requested, and state the override in the handout.

```bash
verdictledger review revise <review-ref> \
  --range 'main...feature/queue-fix' \
  --request "Re-review the complete branch after the corrections." \
  --verdict accept \
  --body-file /tmp/review-v2.md \
  --json
```

For a branch, include its explicit base. Never overwrite or silently replace an earlier handout.

## Fixed-context independent comparisons

For model comparisons, resolve the target, baseline, goal, references, and evidence once. Inspect `verdictledger context show <context-ref> --repo . --json`; read the exact pinned baseline, goal, reference snapshots or Git objects, and derived evidence paths shown there. Later reviewers must consume those same inputs. Do not create a replacement context for each model.

Each independent run uses `review create` on the shared context. `review revise` creates a new version of one review thread, not a separate model run.

```bash
verdictledger review create \
  --repo . \
  --context <context-ref> \
  --run-label luna-01 \
  --reviewer-provider <provider> \
  --reviewer-model <model-id> \
  --reviewer-effort high \
  --reviewer-harness <harness> \
  --body-file /tmp/luna-review.md \
  --verdict request-changes \
  --no-export \
  --json
```

Record only harness-supplied values. For independent comparison runs, populate every reviewer metadata value supplied by the harness. Optional fields include reviewer session ID, skill SHA-256, harness version, duration, input/output token counts, and cost. The CLI flags are `--reviewer-session-id`, `--reviewer-skill-sha256`, `--reviewer-harness-version`, `--reviewer-duration-ms`, `--reviewer-input-tokens`, `--reviewer-output-tokens`, and `--reviewer-cost-usd`. Never guess model or cost information.

Keep runs blind. Do not expose an earlier model's handout or findings to later reviewers. `--no-export` keeps handouts out of the repository root; for strict blindness, also prevent reviewers from accessing prior canonical records through the shared data mount or use isolated sessions/workspaces. Export chosen handouts only after every run is complete.

```bash
verdictledger review list \
  --repo . \
  --context <context-ref> \
  --model <model-id> \
  --run-label luna-01

verdictledger review compare \
  --repo . \
  --context <context-ref> \
  --output ./review-comparison.md
```

Comparison uses the latest version of each selected review and requires at least two unique reviews from one shared context. It reports target, baseline hash, task/plan provenance, reviewer fields, verdicts, `repository_handout_path`, and canonical record paths. Missing reviewer metadata and assessment sidecars are flagged. Assessment-dependent metrics are null for unscored runs. Explicitly selected duplicate reviews and reviews from another context are rejected. A relative report path is delivered under the project root. Verdict agreement alone does not establish model quality.

### Optional structured assessments

Pass `--assessment-file <json>` to `review create` or `review revise` when the reviewer can supply structured results. The JSON is validated and persisted beside the canonical Markdown version. Never reconstruct assessment data from Markdown. Assessments are optional for ordinary reviews, but required for model-comparison, benchmarking, and adjudication runs. The schema contains `schema_version: 2` and optional arrays named `criteria`, `plan_todos`, `task_todos`, `findings`, and `validation`. Criteria and both todo kinds use `satisfied`, `not_satisfied`, `unclear`, or `not_assessed`. A plan-todo assessment has an ID, assessment, and evidence. A task-todo assessment has an ID, assessment, evidence, and optional `claimed_status`; the status must match the pinned Taskledger claim and is copied from context when omitted. These namespaces must not be merged. Assessment IDs must be unique within each array and belong to the pinned context. Findings require an ID, severity (`P0` through `P3`), title, location, scenario, impact, and required correction. Validation results use `passed`, `failed`, or `not_run`.

Example assessment:

```json
{
  "schema_version": 2,
  "criteria": [
    {
      "id": "ac-0001",
      "assessment": "satisfied",
      "evidence": ["file.py:12", "test_x"]
    }
  ],
  "plan_todos": [
    {
      "id": "plan-todo-0001",
      "assessment": "satisfied",
      "evidence": ["test_x"]
    }
  ],
  "task_todos": [
    { "id": "todo-0001", "assessment": "satisfied", "evidence": ["test_x"] }
  ],
  "findings": [
    {
      "id": "F001",
      "severity": "P1",
      "title": "Missing validation",
      "location": "verdictledger/cli.py:12",
      "scenario": "Invalid input reaches the command.",
      "impact": "The command accepts an invalid review.",
      "required_correction": "Reject invalid input.",
      "validation": ["test_invalid_input"]
    }
  ],
  "validation": [{ "command": "pytest -q", "result": "passed" }]
}
```

To score against an adjudicated reference, supply it explicitly:

```bash
verdictledger review compare \
  --repo . \
  --context <context-ref> \
  --adjudication-file /path/to/adjudication.json \
  --output ./review-comparison.md \
  --json
```

The adjudication document has `schema_version: 2`, canonical `findings` entries containing `id`, `severity`, and `title`, and `review_adjudications` that map a review-local finding ID plus review/version to a canonical finding or mark it invalid. Optional fields are `mandatory_criteria` IDs and `expected_verdict`. A local finding without a mapping is unadjudicated, not automatically a false positive. For example:

```json
{
  "schema_version": 2,
  "findings": [
    { "id": "G001", "severity": "P1", "title": "Missing validation" }
  ],
  "review_adjudications": [
    {
      "review_ref": "vl:review-0001",
      "version": 1,
      "finding_id": "F001",
      "result": "match",
      "gold_id": "G001"
    },
    {
      "review_ref": "vl:review-0001",
      "version": 1,
      "finding_id": "F002",
      "result": "invalid"
    }
  ],
  "mandatory_criteria": ["ac-0001"],
  "expected_verdict": "request-changes"
}
```

Metrics include `blocking_detection_recall`, which measures detection of canonical P0/P1 findings and does not measure severity accuracy. `blocking_false_positives` counts explicitly invalid local findings reported as P0/P1. Other per-review metrics cover mandatory criterion coverage, evidence completeness, expected-verdict correctness, and unadjudicated findings. Assessment-dependent metrics are null when an assessment is missing; reviewer efficiency averages may still include supplied metadata from those runs. Undefined ratios are null.

Model-level `confirmed_finding_stability` is pairwise Jaccard overlap across canonical matched findings. It is not general finding stability because unmatched findings are not clustered. `unique_true_positives` counts canonical findings detected by one model and not the other compared models. Verdictledger does not create adjudications, infer findings from prose, invent resource measurements, or declare a model sufficient automatically.

Plan requirements and Taskledger task-todo claims are separate values in the pinned goal when the public API has no explicit per-item link. In the installed API their namespaces are `plan-todo-*` and `todo-*`; a plan-level `source_plan_id` does not identify a specific todo. Verify each independently.

Canonical contexts, baselines, review records, assessment sidecars, and snapshots stay on resolved Ledgercore mounts. Repository-root Markdown handouts and comparison reports are delivery artifacts; do not create `.verdictledger`, move canonical data into Git, or edit `.gitignore` automatically.
