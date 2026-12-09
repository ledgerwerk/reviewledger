# reviewledger

`reviewledger` captures immutable review inputs and stores append-only Markdown handouts. It does not reason, infer severity, or call an LLM. The agent performs the review and is responsible for findings and verdicts.

## Requirements and installation

Requirements: Python 3.10+, Git, and Ledgercore 0.6.x.

```bash
python -m pip install -e ".[dev]"
```

Taskledger integration is optional. Install the extra when task-based goal resolution is needed:

```bash
python -m pip install "reviewledger[taskledger]"
```

Taskledger is not a mandatory dependency. Without it, inline goals, goal files, and explicit generic reviews remain available.

## Storage and initialization

Initialize from the repository root:

```bash
reviewledger init --repo . --json
```

By default, the source repository contains only Ledgercore registration and Reviewledger configuration:

```text
source repository:
.ledger/ledger.toml
.ledger/ledger.local.toml                 # optional machine-local overrides
.ledger/reviewledger/.ledger-project.toml
```

Durable Reviewledger data defaults to the external Ledgercore store at `../ledger/reviewledger/<project-uuid>/data`. Derived evidence uses a separate cache mount. Use `reviewledger path` to print the resolved data path.

The `data` mount can be selected explicitly with `--data-storage external`, `--data-storage project`, or `--data-storage user-data`. The external root defaults to `../ledger` and can be changed with `--external-root`. `--local-storage-override` writes a machine-local mount override. Avoid project storage for routine review data unless deliberately requested.

Committed diffs, status, statistics, commit lists, and tracked references are regenerated from pinned Git objects and cached. Reviewledger persists worktree snapshots and other content that cannot be reconstructed from Git. It does not copy reconstructable committed evidence into durable records or create dynamic review data in the source repository.

## Baselines

The agent authors policy. Start from the structural template:

```bash
reviewledger baseline template --output /tmp/review-baseline.md
reviewledger baseline validate --body-file /tmp/review-baseline.md --json
```

Read policy and contributor instructions in full, inspect relevant CI, lint and test configuration, and record compatibility guarantees and known debt explicitly. Do not invent historical evidence or assume migration compatibility for development-only data.

Resolve the review target before learning a baseline. For committed targets, pass the target's resolved base SHA as `--source-revision` so tracked policy sources are read from pre-change content:

```bash
reviewledger baseline create \
  --repo . \
  --request "Learn the policy in the repository guidelines." \
  --source REVIEW_GUIDELINE.md \
  --source CONTRIBUTING.md \
  --source-revision <target-base-sha> \
  --body-file /tmp/review-baseline.md \
  --activate \
  --json
```

Standalone baseline creation defaults to `HEAD`. If policy is intentionally learned from the target head, pass that revision explicitly and disclose the choice in the handout. User-supplied policy documents outside the target remain allowed and are stored as verified snapshots when Git cannot represent them.

Use `baseline show --active`, `baseline list`, and `baseline show <ref>` to inspect records. `baseline revise <ref>` creates a new immutable version. Activation changes the state pointer, not prior records.

## Goal-aware review contexts

A context pins the target, baseline, goal, criteria, provenance, references, and evidence descriptors. A context requires an active baseline unless `--baseline <ref>` is supplied.

Choose one goal source:

- `--task active` or `--task <task-ref>` resolves a Taskledger task and defaults to its accepted plan.
- `--plan-version <n>` or `--use-latest-plan` explicitly overrides the accepted-plan default. These options require `--task`.
- `--goal "..."` or `--goal-file <path>` supplies a standalone goal.
- `--generic` explicitly records that task compliance is not evaluated.

Use `--request` only as optional review-focus text. It is not a substitute for the goal or accepted plan. Do not silently downgrade an unavailable Taskledger task or accepted plan to a generic review.

Task-based example:

```bash
reviewledger context create \
  --repo . \
  --range 'main...feature/queue-fix' \
  --task active \
  --request "Review the full branch for merge readiness." \
  --ref plan.md \
  --json
```

Generic and inline-goal examples:

```bash
reviewledger context create \
  --repo . --revision HEAD --generic --json

reviewledger context create \
  --repo . --worktree \
  --goal-file /tmp/change-goal.md \
  --request "Focus on error recovery." \
  --json
```

Targets are mutually exclusive: `--revision`, `--range`, `--branch`, or `--worktree`. A two-dot range compares its resolved left and right commits. A three-dot range uses their merge base. Branch capture requires an explicit `--base`; do not guess a remote review base. A revision defaults to its first parent, and a worktree capture pins the current `HEAD` plus staged, unstaged, and untracked content.

Inspect the context with `reviewledger context show <context-ref> --repo . --json`. The output contains normalized goal and target provenance, the default baseline source revision, references, and paths for derived patch, status, stat, and commit evidence. Read the pinned baseline, goal, and all relevant evidence. Use `git show <captured-head>:path/to/file.py` when the checkout differs from the target. For a worktree review, inspect the captured snapshot.
For every acceptance criterion, record an assessment and evidence. Verify Taskledger's accepted-plan requirements and current task-todo claims independently. The public integration exposes these as separate `plan-todo-*` and `todo-*` identifiers without a per-item link, so do not correlate them by matching text or IDs. A task todo marked `done` is not proof of implementation. After goal verification, perform a separate general code review of the full net diff.

## Review handouts

For goal-aware reviews, place goal verification before general findings and include:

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

List each criterion with mandatory status, assessment, and evidence. For every Taskledger todo, distinguish its stored claim from the review assessment and cite evidence. State explicitly when no todo list applies. Keep independent general review distinct from goal compliance.

For a generic review, `## Goal` must state:

> No task/goal contract was supplied. This is a generic code-quality/correctness review; requirement fulfillment was not evaluated.

For each finding, include a stable handout-local ID, severity, changed location, concrete scenario, impact, required correction, and validation. Separate blocking findings, should-fix findings, and nits. State when a subsection is empty. Put uncertainty in questions or residual risk. Use `## Decision` in the Markdown body; the verdict is stored in front matter.

Persist an authored handout:

```bash
reviewledger review create \
  --repo . \
  --context <context-ref> \
  --verdict <accept|request-changes|blocked|needs-review> \
  --body-file /tmp/review-handout.md \
  --json
```

The body is persisted as authored, with final-newline normalization. Review create and revise export byte-identical handouts by default. JSON keeps the repository delivery path (`handout_path`) separate from the canonical external record path (`record_path`). Use `--output <file-or-directory>` to choose delivery or `--no-export` to suppress it; `review export <review-ref> --version <n>` retries delivery later. Export collisions never overwrite unrelated files, and the persisted record remains available for retry.

## Fixed-context and blind comparisons

For independent model runs, create one context and reuse its `context_ref`. Before each review, inspect `reviewledger context show <context-ref> --repo . --json` and read the exact pinned baseline, goal, plan, references, and derived evidence paths shown there. Use the captured commit or snapshot paths, not a newly created context or whichever files happen to be checked out.

Each independent run uses `review create`. `review revise` creates a new version of one logical review thread and is for longitudinal re-review, not an independent model run.

```bash
reviewledger review create \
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

Supply reviewer metadata when the harness knows it. Available options also include `--reviewer-session-id`, `--reviewer-skill-sha256`, `--reviewer-harness-version`, `--reviewer-duration-ms`, `--reviewer-input-tokens`, `--reviewer-output-tokens`, and `--reviewer-cost-usd`. Reviewledger does not guess model identity or cost data.

For blind runs, do not show earlier reviews to later reviewers. `--no-export` keeps handouts out of the repository root; for strict blindness, also prevent reviewers from accessing prior canonical records through the shared data mount or use isolated sessions/workspaces. Export handouts only after all compared runs finish. `review list --context <context-ref> --model <model-id> --run-label <label>` filters independent runs. Compare latest versions of the selected reviews with:

```bash
reviewledger review compare \
  --repo . \
  --context <context-ref> \
  --json

reviewledger review compare \
  --repo . \
  --context <context-ref> \
  --output ./review-comparison.md
```

The comparison reports that the input context is shared, along with target, baseline hash, task/plan provenance, reviewer metadata, verdicts, handout paths, and canonical record paths. It flags missing reviewer metadata and rejects explicitly selected reviews from a different context. A relative comparison output path is delivered under the project root. Verdict agreement alone does not establish model quality.

Structured assessments are optional JSON supplied on `review create` or `review revise` with `--assessment-file`. They are validated and stored beside the canonical Markdown record, not inferred from Markdown. The document may contain `schema_version: 1` and `criteria`, `todos`, `findings`, and `validation` arrays. Criteria and todo assessments use `satisfied`, `not_satisfied`, `unclear`, or `not_assessed`; findings require a stable ID, severity (`P0` through `P3`), title, location, scenario, impact, and required correction; validation results are `passed`, `failed`, or `not_run`.

```json
{
  "schema_version": 1,
  "criteria": [{"id": "ac-0001", "assessment": "satisfied", "evidence": ["file.py:12"]}],
  "todos": [{"id": "todo-0001", "claimed_status": "done", "assessment": "satisfied", "evidence": ["test_x"]}],
  "findings": [{"id": "F001", "severity": "P1", "title": "Missing check", "location": "cli.py:12", "scenario": "Invalid input reaches the command.", "impact": "An invalid review is accepted.", "required_correction": "Reject invalid input.", "validation": ["test_invalid_input"]}],
  "validation": [{"command": "pytest -q", "result": "passed"}]
}
```

To compare against supplied adjudication data, use `review compare --adjudication-file <gold.json>`. The gold document has `schema_version: 1`, finding objects with `id`, `severity`, and `status` (`confirmed` or `invalid`), optional `mandatory_criteria` IDs, and optional `expected_verdict`. Metrics use only that adjudication and supplied assessment/metadata fields; Reviewledger does not create adjudications, parse Markdown, or invent cost/token data.

Canonical contexts, baselines, reviews, assessment sidecars, and snapshots stay on resolved Ledgercore mounts. Repository-root Markdown files are delivery artifacts only. Do not create `.reviewledger`, move canonical data into Git, or edit `.gitignore` automatically.

## Corrections and re-review

Review revisions are append-only. Re-review the complete final net diff against the intended original base unless the user requests a narrower scope. By default, `review revise` reuses the baseline and goal plan pinned by the prior review, even if the active baseline or Taskledger plan changed. Override them only when explicitly requested and disclose the override in the handout.

```bash
reviewledger review revise <review-ref> \
  --range 'main...feature/queue-fix' \
  --request "Re-review the complete branch after the corrections." \
  --verdict accept \
  --body-file /tmp/review-v2.md \
  --json
```

For branch recapture, include `--branch <branch> --base <base>`. A new context records which review it follows. Never overwrite an earlier handout.

## Inspect records

```bash
reviewledger baseline list --json
reviewledger baseline show --active --json
reviewledger context show <context-ref> --json
reviewledger review show <review-ref> --version 1 --json
reviewledger review list --json
reviewledger path
```

## Development and limits

```bash
pytest
ruff check .
mypy reviewledger
python -m build
```

Reviewledger does not embed an LLM, perform autonomous review reasoning or fixes, call GitHub/GitLab APIs, post PR comments, fetch remote branches, or migrate development-only pre-release storage. Findings are Markdown. Worktree capture requires an existing `HEAD` commit.
