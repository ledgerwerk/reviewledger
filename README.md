# reviewledger

`reviewledger` is a CLI and immutable evidence store for coding-agent reviews. It does not reason or call an LLM. The agent performs the review; reviewledger captures the request, references, target snapshot, learned baseline, and authored Markdown handout.

The project stores its Ledgercore registration, configuration, and data under `.ledger`. It does not discover or migrate legacy `.reviewledger` directories.

## Requirements and installation

Requirements: Python 3.10+, Git, and `ledgercore>=0.6.1,<0.7`.

```bash
python -m pip install -e ".[dev]"
```

## Initialize and learn a baseline

Initialize from the repository root:

```bash
reviewledger init
```

This registers reviewledger with Ledgercore schema 3 and project storage under `.ledger/reviewledger`. Initialization is safe to repeat. There are no storage-class options.

When establishing or relearning repository policy, generate and edit the template:

```bash
reviewledger baseline template --output /tmp/review-baseline.md --json
```

The learning pass is performed by the agent. Read all user-supplied guidelines in full, inspect repository-local contributor rules and relevant CI, lint, and test configuration, and inspect local Git history or incidents when requested. Record hard correctness and security rules, expected validation, conventions with operational cost, preferences, and known pre-existing debt separately. Do not claim historical evidence that was not inspected.

Validate the authored baseline, then store and activate it with exact request and source provenance:

```bash
reviewledger baseline validate \
  --body-file /tmp/review-baseline.md \
  --json

reviewledger baseline create \
  --repo . \
  --request "Learn the review policy in the repository guidelines." \
  --source REVIEW_GUIDELINE.md \
  --source CONTRIBUTING.md \
  --body-file /tmp/review-baseline.md \
  --activate \
  --json
```

Use `baseline show --active`, `baseline list`, and `baseline show <ref>` to inspect records. `baseline revise <ref>` creates a new immutable version and can optionally activate it. Activation changes the index pointer, not prior records.

## Capture a review context

A context pins an active baseline by default. Pass `--baseline <ref>` to select one explicitly. Context creation fails if neither is available.

For commits developed directly on a branch, capture the whole range as one net diff:

```bash
reviewledger context create \
  --range 'HEAD~4..HEAD' \
  --request "Review these commits against the learned baseline." \
  --ref plan.md \
  --json
```

Two-dot ranges compare the resolved left and right commits. Three-dot ranges use the merge base of the left and right commits. For a feature branch, state the base explicitly:

```bash
reviewledger context create \
  --branch feature/queue-fix \
  --base main \
  --request "Review this branch for merge readiness." \
  --json
```

A branch capture compares the merge base of `main` and the feature head to the feature head. A single revision can use its first parent or an explicit `--base`. Use `--worktree` for staged and unstaged tracked changes plus complete untracked file bytes:

```bash
reviewledger context create \
  --worktree \
  --request "Review the current changes." \
  --ref plan.md \
  --json
```

Targets are mutually exclusive. The context JSON includes the pinned baseline, target selector and resolved commits, and paths for the baseline, request, references, patch, status, diff stat, commit list, and untracked files. Read the baseline and all captured evidence before reviewing. The patch is the primary change input. The commit list is secondary hygiene and context evidence.

For committed targets, inspect surrounding source at the captured head, not an unrelated checkout. For example, use `git show <captured-head>:path/to/file.py` and, when needed, inspect the captured base too. For a worktree context, inspect the live worktree. Tool-owned `.ledger/reviewledger/**` artifacts and `.ledger/ledger.toml` are excluded from worktree capture.

## Review discipline and handout

Tests passing do not by themselves justify acceptance. Confirm behavior against the request, pinned baseline, target code, and relevant contracts. A finding requires a changed location and a concrete failure scenario. Separate confirmed defects from questions and risks. Do not report untouched pre-existing debt as a target defect, turn preferences into P1/P2 findings, or repeat formatter and linter noise without an additional concrete impact. Record which validation commands ran and which did not.

Use this severity calibration:

- **P0/P1:** blockers, such as data loss, security failures, normal-use functional defects, or material scope and compatibility errors.
- **P2/P3:** non-blocking operational, maintainability, convention, or wording feedback. These do not block by themselves.

Write one coherent Markdown handout. Include stable handout-local finding IDs such as `F001`, ordered by severity. Each finding should state location, relevant baseline rule, scenario, observed behavior, impact, required correction, and validation. Put uncertainty in questions or risks, not in confirmed findings. Do not add a competing `## Verdict` section. The verdict belongs in front matter; the body uses `## Decision`.

```bash
reviewledger review create \
  --context rv:context-0001 \
  --verdict request-changes \
  --body-file /tmp/review-handout.md \
  --json
```

The body is persisted as authored, with only final-newline normalization. JSON returns `handout_path` and the pinned `baseline_ref`. Return the verdict, highest-severity findings, and handout path to the user.

Useful handout sections are:

```markdown
## Decision

## Target

## Findings

### Blocking / critical

### Should fix

### Nits

## Questions / missing evidence

## Pre-existing observations

## Validation performed

## Residual risk
```

State explicitly when a finding subsection has no findings.

## Corrections and re-review

Review revisions are append-only. By default, `review revise` reuses the baseline pinned by the prior review, even if the active baseline has since changed. Pass `--baseline <ref>` to override it. When code has changed, recapture the complete final net diff against the original intended base, unless the user specifically requests a fix-only review.

```bash
reviewledger review revise rv:review-0001 \
  --range 'main...feature/queue-fix' \
  --request "Re-review the complete branch after the corrections." \
  --verdict accept \
  --body-file /tmp/review-v2.md \
  --json
```

For branch recapture, use `--branch <branch> --base <base>`. A new context records `based_on_review`, and each new handout version preserves its prior version. An explicit baseline override is available:

```bash
reviewledger review revise rv:review-0001 \
  --branch feature/queue-fix \
  --base main \
  --baseline rv:baseline-0002 \
  --request "Re-review against the updated policy." \
  --verdict request-changes \
  --body-file /tmp/review-v3.md \
  --json
```

## Inspect records

```bash
reviewledger baseline list --json
reviewledger baseline show --active --json
reviewledger context show rv:context-0001 --json
reviewledger review show rv:review-0001 --version 1 --json
reviewledger review list --json
reviewledger path
```

## Storage layout

```text
.ledger/reviewledger/data/
├── store.json
├── baselines/
│   ├── index.json
│   └── baseline-0001/
│       ├── metadata.json
│       └── baseline.md
├── changes/change-0001/
│   ├── metadata.json
│   ├── patch.diff
│   ├── status.txt
│   ├── stat.txt
│   ├── commits.txt
│   └── untracked/
├── inputs/input-0001/
├── contexts/context-0001/context.json
└── reviews/review-0001/
    ├── index.json
    ├── review-0001-v0001.md
    └── review-0001-v0002.md
```

Baseline, change, context, input, and review-version records are immutable. Indexes allocate IDs and point to active or latest records. Documents remain ordinary Markdown, JSON, TOML, and Git patch files.

## Development

```bash
pytest
ruff check .
mypy reviewledger
python -m build
```

## Limits

The package does not embed an LLM, perform autonomous review reasoning or fixes, call GitHub/GitLab APIs, post PR comments, fetch remote branches, or migrate legacy storage. Findings are Markdown in this iteration. Worktree capture requires an existing `HEAD` commit.
