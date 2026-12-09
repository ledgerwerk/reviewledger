# Fixed-context comparisons

A useful comparison varies the reviewer while keeping the input fixed. Resolve
one target, baseline, goal, references, and evidence bundle. Reuse its
`context_ref` for every independent run.

## Independent runs and blindness

Each independent reviewer creates a separate review thread with `review create`. `review revise` appends a version to one thread and is not another
independent run. Record reviewer metadata supplied by the harness. Do not guess
provider, model, effort, duration, token counts, or cost. Duration and token
counts must be non-negative integers; cost must be finite and non-negative.

Keep runs blind. Do not show earlier findings or handouts to later reviewers.
`--no-export` suppresses the default repository handout. Strict blindness may
also require isolated sessions or workspaces that cannot read earlier canonical
records through the shared data mount.

## Structured assessments

Assessment sidecars are optional for ordinary reviews. Supply
`--assessment-file` when a comparison needs structured scoring. The current
assessment schema is version 2:

```json
{
  "schema_version": 2,
  "criteria": [
    { "id": "ac-0001", "assessment": "satisfied", "evidence": ["test_x"] }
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
      "impact": "An invalid review is accepted.",
      "required_correction": "Reject invalid input.",
      "validation": ["test_invalid_input"]
    }
  ],
  "validation": [{ "command": "pytest -q", "result": "passed" }]
}
```

Assessment IDs must be unique within their array and belong to the pinned
context. Plan requirements and Taskledger task claims are separate namespaces.
The sidecar is validated and persisted beside the review version; it is not
inferred from Markdown.

## Adjudication

Adjudication is supplied explicitly with `review compare --adjudication-file <file>`. The version-2 document contains canonical findings
with unique `id`, `severity`, and `title`, plus `review_adjudications` rows
keyed by `review_ref`, `version`, and review-local `finding_id`. A row has
`result: "match"` and a `gold_id`, or `result: "invalid"` without a `gold_id`.
Optional fields are `mandatory_criteria` and `expected_verdict`.

Every mapping refers to a selected review version and an existing local
finding. A canonical match links a local finding ID to one canonical finding
ID. Unmapped local findings remain unadjudicated, not false positives. Use
stable canonical IDs across runs to support cross-run metrics.

## Metrics and availability

Comparison requires at least two unique reviews from the same context. By
default it selects the latest review versions for that context. Explicitly
selected duplicate reviews and mixed-context reviews are rejected.

With adjudication, per-review metrics include:

- `blocking_detection_recall`: matched canonical P0/P1 findings divided by
  canonical P0/P1 findings. This measures detection, not whether the review
  assigned the same severity as the canonical finding.
- `blocking_false_positives`: explicitly invalid local findings whose reported
  severity is P0 or P1.
- `criterion_coverage`: assessed mandatory criteria divided by mandatory
  criteria supplied in adjudication.
- `evidence_completeness`: matched canonical findings with location, scenario,
  and validation evidence divided by matched canonical findings.
- `verdict_correct`: whether the recorded verdict matches `expected_verdict`,
  when one is supplied.
- `unadjudicated_findings`: reported local findings without an explicit
  adjudication mapping.

Assessment-dependent metrics are `null` for a review without an assessment.
Verdict correctness may still be available when an expected verdict is
provided. Undefined ratios are `null`. The report counts scored and unscored
reviews and names reviews missing assessments. Reviewer efficiency averages
use supplied metadata and can include runs without assessments.

Model-level `confirmed_finding_stability` is the mean pairwise Jaccard overlap
of canonical matched-finding sets across scored runs. It is not general finding
stability: unmatched findings have not been clustered. `unique_true_positives`
counts canonical findings detected by one model and not by the other compared
models. Efficiency fields report averages of supplied duration, token, and cost
values; missing values are not estimated.

Verdict agreement alone is not model quality. Results depend on the target,
assessment completeness, adjudication quality, and reviewer metadata. A metric
with no meaningful denominator remains `null`; do not reinterpret missing data
as zero or as a passing score.
