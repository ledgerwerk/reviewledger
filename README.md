# reviewledger

`reviewledger` is a small CLI and storage layer for coding-agent reviews. It does
not call an LLM. A coding agent performs the analysis, while reviewledger makes
the evidence durable and inspectable:

- the exact user request,
- plan or reference files,
- a Git commit patch or current worktree state,
- the review verdict and findings,
- later review versions created from follow-up points.

The package source lives directly in `./reviewledger`; there is no `src/`
directory. Versioning is dynamic through `hatch-vcs`. The harness skill lives at
`skills/reviewledger/SKILL.md` and is not included in the wheel package.

## Install

```bash
python -m pip install -e ".[dev]"
```

Requirements: Python 3.10+, Git, and `ledgercore` 0.5.x.

## Initialize

From a Git repository:

```bash
reviewledger init
```

This adds a schema-3 registration to `.ledger/ledger.toml`, creates
`.ledger/reviewledger/config.toml`, and initializes a project-bound `data` mount.
The default data location is:

```text
.ledger/reviewledger/data
```

Other Ledgercore storage classes are available:

```bash
reviewledger init --storage user-data
reviewledger init --storage external --external-root ../ledger
```

## Review a commit or PR head

First ingest the exact request, references, and Git change:

```bash
reviewledger context create \
  --revision 4fe0a7c \
  --request "Review this PR and tell me whether it can be accepted." \
  --ref plan.md \
  --json
```

The result identifies a context such as `rv:context-0001` and prints paths to the
stored patch, status, request, and reference copies. The coding agent reads those
artifacts, inspects the repository, runs validation, and writes a Markdown body.

For a multi-commit PR, pass the PR base explicitly so the snapshot covers the
whole range rather than only the head commit's first-parent delta:

```bash
reviewledger context create \
  --revision <pr-head> \
  --base <pr-base> \
  --request "Review this PR and tell me whether it can be accepted." \
  --ref plan.md
```

```bash
reviewledger review create \
  --context rv:context-0001 \
  --verdict accept \
  --body-file /tmp/review.md \
  --json
```

Verdicts are:

- `accept`: no known blocking issue; acceptance criteria are met.
- `request-changes`: one or more actionable blockers remain.
- `blocked`: the review cannot be completed because required evidence is absent.
- `needs-review`: analysis is incomplete or requires a specialist decision.

## Review uncommitted file changes against a plan

`--worktree` captures staged and unstaged tracked changes plus the complete bytes
of untracked files. Tool-owned `.ledger/reviewledger/**` records and the
reviewledger registration change in `.ledger/ledger.toml` are excluded to prevent
recursive self-capture:

```bash
reviewledger context create \
  --worktree \
  --request "Do the file changes fulfill plan.md?" \
  --ref plan.md
```

## Add follow-up review points

A follow-up creates a new context and a new document version. Without a new
`--revision` or `--worktree`, it reuses the original immutable change snapshot:

```bash
reviewledger review revise rv:review-0001 \
  --request "Re-check error handling and the packaging boundary." \
  --ref plan.md \
  --verdict request-changes \
  --body-file /tmp/review-v2.md
```

To review updated local changes instead:

```bash
reviewledger review revise rv:review-0001 \
  --worktree \
  --request "Re-review after the fixes." \
  --verdict accept \
  --body-file /tmp/review-v3.md
```

## Inspect records

```bash
reviewledger context show rv:context-0001 --json
reviewledger review show rv:review-0001
reviewledger review show rv:review-0001 --version 1
reviewledger review list
reviewledger path
```

## Storage layout

```text
.ledger/reviewledger/data/
├── .ledger-project.toml
├── changes/change-0001/
│   ├── metadata.json
│   ├── patch.diff
│   ├── status.txt
│   └── untracked/...
├── inputs/input-0001/
│   ├── metadata.json
│   └── request.txt
├── contexts/context-0001/context.json
└── reviews/review-0001/
    ├── index.json
    ├── review-0001-v0001.md
    └── review-0001-v0002.md
```

Every review points to a context; every context points to one change snapshot,
one request input, and zero or more reference inputs. The stored documents remain
ordinary UTF-8 Markdown, JSON, TOML, and patch files.

## Development

```bash
python -m pytest
python -m ruff check .
python -m mypy reviewledger
python -m build
```

## MVP limits

- A revision must already exist in the local Git repository. The MVP does not
  call GitHub/GitLab APIs or post PR comments.
- The coding agent supplies the review reasoning and Markdown body; reviewledger
  persists and versions it.
- Worktree capture requires an existing `HEAD` commit.
- Tracked changes are stored as a Git binary patch; untracked files are stored as
  complete bytes.
- Record allocation is create-only and safe against ID overwrite, but a context
  creation spans multiple files and is not a database transaction. A failed run
  may leave unreferenced input or change records that can be cleaned later.
- Findings are Markdown in the MVP. A future schema can add structured finding
  records, GitHub review export, signatures, and policy gates.
