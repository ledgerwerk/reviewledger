# Reviewledger

Reviewledger captures reproducible code-review inputs, provenance, structured
assessments, and append-only Markdown review records. It does not perform
review reasoning or call an LLM. A human or agent harness reviews the pinned
evidence and authors the result.

## Install

```bash
python -m pip install reviewledger
```

For optional Taskledger task and plan resolution:

```bash
python -m pip install "reviewledger[taskledger]"
```

Reviewledger requires Python 3.10 or later and Git. See the [installation
guide](docs/installation.md) for development and skill installation.

## Quickstart

Run from the target repository. This example uses a committed range named
`main...feature/my-change`:

```bash
reviewledger init --repo .
reviewledger baseline template --output /tmp/review-baseline.md
# Edit the file to record repository-specific policy.
reviewledger baseline validate --body-file /tmp/review-baseline.md --json
TARGET_BASE_SHA="$(git merge-base main feature/my-change)"
reviewledger baseline create \
  --repo . \
  --request "Record repository review policy." \
  --source-revision "$TARGET_BASE_SHA" \
  --body-file /tmp/review-baseline.md \
  --activate
```

Capture a goal-aware context and keep its reference:

```bash
CONTEXT_REF="$(
  reviewledger context create \
    --repo . \
    --range 'main...feature/my-change' \
    --goal "Implement the requested behavior without regressions." \
    --json |
    python -c 'import json, sys; print(json.load(sys.stdin)["context_ref"])'
)"
reviewledger context show "$CONTEXT_REF" --repo . --json
```

Read the pinned baseline, goal, and evidence before reviewing. Prepare a
reviewer-authored handout at `/tmp/review-handout.md`, then persist it:

```bash
REVIEW_REF="$(
  reviewledger review create \
    --repo . \
    --context "$CONTEXT_REF" \
    --verdict request-changes \
    --body-file /tmp/review-handout.md \
    --json |
    python -c 'import json, sys; print(json.load(sys.stdin)["review_ref"])'
)"
reviewledger review show "$REVIEW_REF" --repo . --version 1 --json
```

The result distinguishes canonical `record_path` from the default delivery
`handout_path`. For the complete workflow, see the
[quickstart guide](docs/quickstart.md).

## Data and comparisons

Baselines, contexts, review records, assessment sidecars, and worktree
snapshots live on resolved Ledgercore mounts. Repository-root Markdown files
and comparison reports are delivery artifacts. Default initialization does
not create a repository-local Reviewledger data store.

Independent comparisons reuse one pinned context and use separate review
threads. Optional version-2 assessment and adjudication data support
transparent metrics; missing assessments remain unscored rather than being
silently treated as zero. See [storage](docs/storage.md),
[Taskledger integration](docs/taskledger-integration.md), and
[comparison guidance](docs/comparisons.md).

## Documentation and development

The [full documentation](docs/index.md) covers the workflow, schemas, storage,
CLI, and comparison limits. The operational agent instructions are in
[`skills/reviewledger/SKILL.md`](skills/reviewledger/SKILL.md).

Install development and documentation dependencies with
`python -m pip install -e ".[dev,docs]"`. Run `pytest -q`, `ruff check .`,
`mypy reviewledger`, and the warning-clean Sphinx build documented in
[development](docs/development.md). Reviewledger is an alpha project. See the
canonical [release history](docs/changelog.md).
