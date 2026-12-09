# Concepts

## Baseline

A baseline is an immutable, versioned record of repository review policy. It
contains rules for scope, severity, compatibility, evidence, validation, and
known debt. The reviewer authors and applies the policy. Activating a baseline
changes the default pointer; it does not rewrite previous records.

## Context and Git target

A context is the pinned input bundle for a review. It records a Git target, a
baseline, a goal contract, optional references, and evidence descriptors.
Committed Git evidence is regenerated from pinned Git objects. A worktree
context snapshots staged, unstaged, and untracked content relative to the
captured `HEAD`.

Targets are one of a revision, range, branch, or worktree. Two-dot ranges use
the resolved left and right commits. Three-dot ranges use their merge base.
Branch capture requires an explicit base. A revision uses its first parent as
the default base when one exists.

Context output includes `target_base_revision`. It is target provenance, using
the target base or falling back to its head when there is no base. It is not a
claim about which revision supplied the baseline policy.

## Goal contract, plan requirement, and task claim

A goal contract describes the requested behavior and may include criteria,
accepted-plan requirements, and materialized Taskledger task-todo claims.
Taskledger integration exposes plan requirements and task claims separately.
Their IDs use `plan-todo-*` and `todo-*` namespaces. There is no per-item link
between them, so matching text or IDs does not establish a relationship.

A stored Taskledger status such as `done` is a claim to verify, not proof that
implementation exists. A generic context explicitly records that task
fulfillment is not evaluated.

## Review thread and version

A review thread is one logical reviewer record. Creating an independent review
creates another thread. Revising a review appends a version to the same thread
and preserves its provenance. Revisions are appropriate for longitudinal
re-review, not for independent model runs.

## Canonical record and handout

Canonical contexts, baselines, review versions, assessment sidecars, and
worktree snapshots live on resolved Ledgercore mounts. A Markdown handout is a
delivery artifact. The default handout is byte-identical to the canonical
review body and is exported to the repository root unless export is suppressed
or redirected. Comparison reports are also delivery artifacts.

Create, revise, and export command results use `handout_path` for the requested
delivery. Review show, list, and compare include `repository_handout_path`; it is
non-null only when the default repository-root copy is present and matches the
canonical record. Custom exports are not discovered through that field.

## Assessment sidecar and adjudication

A structured assessment is optional JSON stored beside a review version. It
records criteria, plan-todo and task-todo assessments, findings, and validation.
It is not reconstructed from Markdown.

An adjudication is an explicit reference dataset for a comparison. It maps
review-local finding IDs plus review/version to canonical finding IDs, or marks
a local finding invalid. Unmapped findings remain unadjudicated; they are not
automatically classified as false positives.

## Independent run versus revision

Use one shared context for comparable runs. Each independent reviewer uses a
separate `review create` call with the same context. Use `review revise` only
when one reviewer thread is re-reviewed. Keep runs blind by preventing later
reviewers from seeing previous handouts and, when needed, canonical records.
See {doc}`comparisons` for metrics and limitations.
