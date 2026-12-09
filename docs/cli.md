# CLI reference

Run `verdictledger --help` or a subcommand's `--help` for complete argument
syntax. Most record commands accept `--repo` and `--json`.

## Project and storage

- `verdictledger init --repo .` registers the project and initializes its
  configured data mount. Use `--data-storage` only to select an intentional
  storage policy.
- `verdictledger path --repo .` prints the resolved data and cache paths.

## Baselines

- `baseline template --output FILE` writes the structural policy template.
- `baseline validate --body-file FILE` checks required headings and severity
  labels.
- `baseline create` records a baseline, using `--source-revision` to pin the
  Git revision used to read tracked policy sources. It activates the baseline
  by default; `--no-activate` preserves the active pointer.
- `baseline revise REF` appends a new version.
- `baseline show`, `baseline list`, and `baseline activate REF` inspect or
  select records.

## Contexts

- `context create` captures one target and pins its baseline, goal, references,
  and evidence. Choose exactly one of `--revision`, `--range`, `--branch`, or
  `--worktree`.
- Goal sources are `--task`, `--goal`, `--goal-file`, and explicit `--generic`.
  `--request` is optional review focus.
- `context show REF --json` exposes pinned provenance and derived evidence
  paths. `target_base_revision` describes the target base, falling back to the
  target head when no base exists. It does not describe the baseline's policy
  source revision.

## Reviews

- `review create` starts an independent review thread.
- `review revise REF` appends a version to that thread.
- `review show REF [--version N]` shows a stored version.
- `review list` filters recorded reviews, including by context, model, and run
  label.
- `review export REF --version N` retries Markdown delivery.
- `review compare --context REF` compares reviews for the context and accepts
  repeated `--review REF` selectors and `--adjudication-file FILE`.

Create, revise, and export results use `handout_path` for the requested
Markdown delivery and `record_path` for canonical data. In show, list, and
compare results include `repository_handout_path`, which is non-null only when
the default repository-root handout is found and matches the canonical body.
Custom export paths are not repository handouts. Comparison requires at least
two unique reviews from the requested context. Comparison `output_path` is a
separate delivery report.

JSON output is intended for machine consumption and rejects non-finite numeric
values. See {doc}`comparisons` for assessment and metric details.
