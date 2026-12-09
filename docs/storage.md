# Storage model

Verdictledger uses Ledgercore project registration and resolved storage mounts.
Default initialization does not create a repository-local Verdictledger data
store.

```text
source repository
  .ledger/ledger.toml
  .ledger/ledger.local.toml                 # optional machine-local overrides
  .ledger/verdictledger/.ledger-project.toml # project marker and configuration

resolved mounts
  canonical data mount
  derived evidence cache mount
  repository-root Markdown delivery handouts
```

## Canonical data

Baselines, contexts, review metadata and bodies, assessment sidecars, and
worktree snapshots are canonical records on the resolved data mount. The
external store is the default and is normally rooted outside the source
checkout. `verdictledger path --repo .` reports the resolved data and cache
paths.

Initialization supports `--data-storage external`, `--data-storage project`,
and `--data-storage user-data`. Project-local storage is an explicit choice,
not the routine default. `--external-root` selects the external root, and
`--local-storage-override` writes a machine-local mount override.

## Derived evidence and delivery

Committed diffs, status, statistics, commit lists, and tracked references are
reconstructed from pinned Git objects and cached. Worktree snapshots preserve the
captured patch, status, statistics, commit list, and untracked content, with hashes
for integrity checks.

Review create and revise export byte-identical Markdown by default to the
repository root. These files are delivery copies, not the canonical record.
Use `--no-export` to suppress them or `--output` to choose another delivery
path. `review export` can retry delivery from a persisted record. Comparison
reports are also delivery artifacts. Verdictledger does not automatically add
storage directories to Git ignore rules.

Do not create a `.verdictledger` directory or move canonical data into Git as an
ad hoc workaround. Inspect the resolved paths with the CLI instead.
