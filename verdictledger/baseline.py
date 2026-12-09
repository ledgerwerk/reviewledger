"""Deterministic review-baseline template and structural validation."""

from __future__ import annotations

import re

BASELINE_SECTIONS = (
    "# Review baseline",
    "## Review contract",
    "## Severity calibration",
    "## Finding bar",
    "## Repository and scope rules",
    "## Compatibility policy",
    "## Project-specific review rules",
    "## Validation expectations",
    "## Known pre-existing debt",
    "## Non-findings and nit boundaries",
    "## Incident evidence",
    "## Open questions",
)

BASELINE_TEMPLATE = """# Review baseline

## Review contract

Describe the review target, repository boundaries, required context inspection,
and API verification rules.

## Severity calibration

- `P0` (blocking): Security breach; data loss or corruption; broken install or
  upgrade; irreversible or duplicated external side effect; or similarly
  catastrophic behavior.
- `P1` (blocking): Confirmed functional bug in normal use; correctness
  regression; wrong scope or permissions; compatibility break; required
  behavior missing; or changed behavior materially unprotected when tests are
  required by this baseline.
- `P2` (non-blocking): Real maintainability, robustness, performance,
  operability, or convention problem with concrete cost, but not a release
  blocker under this baseline.
- `P3` (non-blocking): Naming, wording, local style, or preference-level
  feedback without meaningful correctness or maintenance risk.

Request changes when a confirmed `P0` or `P1` remains. Accept when no known
`P0` or `P1` remains and evidence is sufficient. Use blocked when required
evidence cannot be obtained, and needs-review when a specialist or domain
decision is unresolved. A `P3` is never a blocker.

## Finding bar

A confirmed finding requires a changed-code location, concrete scenario, wrong
behavior or violated invariant, impact, and actionable correction. Record
uncertain concerns as questions, risks, missing evidence, or open review points,
not confirmed defects. Keep unrelated pre-existing problems in their own
section.

## Repository and scope rules

Document repository boundaries, code ownership, coupled repositories, branch
and review scope, and forbidden paths.

## Compatibility policy

State which compatibility guarantees apply to this repository and target. Do not
assume compatibility with development-only formats or unpublished local data unless
a release policy or goal requires it. Record when migration work is out of scope.
For Verdictledger's unpublished development store, a clean reset is acceptable;
do not require migration.


## Project-specific review rules

Group learned project rules under relevant areas such as API compatibility,
security, data integrity, persistence, performance, external systems,
concurrency, tests, UI, internationalization, packaging, and CI.

## Validation expectations

List the commands and checks normally required, plus cases that need special
validation. State which commands were not run.

## Known pre-existing debt

List known issues that must not be re-reported on unrelated changes. State when
touching or depending on each issue brings it into scope. Write `None known.`
when there is no recorded debt.

## Non-findings and nit boundaries

List accepted behavior, known false positives, style preferences that do not
block, and feedback that should remain a nit.

## Incident evidence

Record inspected historical examples, commit hashes, regressions, reversions,
or accepted patterns that justify review rules. Do not invent historical
evidence.

## Open questions

List policy or domain decisions that could not be established confidently.
Write `None.` when no questions remain.
"""


def baseline_template() -> str:
    return BASELINE_TEMPLATE


def validate_baseline(body: str) -> list[str]:
    errors: list[str] = []
    if not body.strip():
        return ["baseline Markdown must not be empty"]

    for heading in BASELINE_SECTIONS:
        if re.search(rf"(?m)^{re.escape(heading)}[ \t]*$", body) is None:
            errors.append(f"missing required section: {heading}")

    severity = re.search(r"(?m)^## Severity calibration[ \t]*$", body)
    if severity is not None:
        next_section = re.search(r"(?m)^## [^\n]+$", body[severity.end() :])
        end = severity.end() + next_section.start() if next_section else len(body)
        section = body[severity.end() : end]
        for value in ("P0", "P1", "P2", "P3"):
            if re.search(rf"\b{value}\b", section) is None:
                errors.append(f"severity calibration must include {value}")
    else:
        for value in ("P0", "P1", "P2", "P3"):
            errors.append(f"severity calibration must include {value}")

    return errors
