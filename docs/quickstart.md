# Quickstart

This example records a generic review of a committed Git range. Replace branch
names, policy text, and review content with the values for your repository.

## Initialize and create a baseline

Run from the target repository:

```bash
verdictledger init --repo . --json
verdictledger baseline template --output /tmp/review-baseline.md
```

Edit the template to describe the repository's review contract, severity
calibration, compatibility policy, validation expectations, and known debt.
Validate and activate it:

```bash
verdictledger baseline validate \
  --body-file /tmp/review-baseline.md --json
TARGET_BASE_SHA="$(git merge-base main feature/my-change)"
verdictledger baseline create \
  --repo . \
  --request "Record the repository review policy." \
  --source-revision "$TARGET_BASE_SHA" \
  --body-file /tmp/review-baseline.md \
  --activate \
  --json
```

For committed targets, use the resolved target base when policy sources should
be read from pre-change content. Baseline creation defaults to `HEAD` when no
source revision is supplied.

## Capture and inspect a context

A context pins the target, active baseline, goal, references, and evidence
provenance. `--generic` is explicit: it records that requirement fulfillment is
not being evaluated.

```bash
CONTEXT_REF="$(
  verdictledger context create \
    --repo . \
    --range 'main...feature/my-change' \
    --generic \
    --request "Review the complete branch for correctness and merge readiness." \
    --json |
    python -c 'import json, sys; print(json.load(sys.stdin)["context_ref"])'
)"
verdictledger context show "$CONTEXT_REF" --repo . --json
```

Read the baseline and every evidence path shown by the context. Review the
captured net diff, not only the current checkout or commit messages. See
{doc}`review-workflow` for the full procedure.

## Persist a review

Write a Markdown handout that includes the generic-review disclaimer required
by the skill, a decision, findings, missing evidence, validation, and residual
risk. Then create the record:

```bash
REVIEW_REF="$(
  verdictledger review create \
    --repo . \
    --context "$CONTEXT_REF" \
    --verdict request-changes \
    --body-file /tmp/review-handout.md \
    --json |
    python -c 'import json, sys; print(json.load(sys.stdin)["review_ref"])'
)"
verdictledger review show "$REVIEW_REF" --repo . --version 1 --json
```

The result includes `review_ref`, `record_path`, and `handout_path`. The record
is canonical data on the resolved Ledgercore mount. The default Markdown
handout is a delivery copy in the repository root.

For goal-aware reviews, use `--goal` or `--goal-file` instead of `--generic`.
Taskledger-based goals are covered in {doc}`taskledger-integration`.
