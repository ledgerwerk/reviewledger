from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from typing import cast

from verdictledger.errors import VerdictLedgerError
from verdictledger.models import (
    AssessmentStatus,
    FindingSeverity,
    GoalContract,
    ReviewAssessment,
    ReviewCriterionAssessment,
    ReviewFinding,
    ReviewPlanTodoAssessment,
    ReviewTaskTodoAssessment,
    ReviewValidation,
    ValidationResult,
)

_ASSESSMENTS = {"satisfied", "not_satisfied", "unclear", "not_assessed"}
_SEVERITIES = {"P0", "P1", "P2", "P3"}
_VALIDATION_RESULTS = {"passed", "failed", "not_run"}


def _mapping(value: object, location: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise VerdictLedgerError(f"assessment {location} must be an object")
    return cast(Mapping[str, object], value)


def _string(value: object, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise VerdictLedgerError(f"assessment {location} must be a non-empty string")
    return value


def _optional_string(value: object, location: str) -> str | None:
    return None if value is None else _string(value, location)


def _string_list(value: object, location: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise VerdictLedgerError(f"assessment {location} must be a list of strings")
    return tuple(cast(list[str], value))


def _rows(value: Mapping[str, object], key: str) -> list[object]:
    rows = value.get(key, [])
    if not isinstance(rows, list):
        raise VerdictLedgerError(f"assessment {key} must be a list")
    return rows


def _assessment(value: object, location: str) -> AssessmentStatus:
    result = _string(value, location)
    if result not in _ASSESSMENTS:
        raise VerdictLedgerError(
            f"assessment {location} has unsupported value {result!r}"
        )
    return cast(AssessmentStatus, result)


def _require_unique(values: tuple[str, ...], location: str) -> None:
    if len(set(values)) != len(values):
        raise VerdictLedgerError(f"assessment {location} identities must be unique")


def parse_review_assessment(value: object) -> ReviewAssessment:
    data = _mapping(value, "document")
    if data.get("schema_version") != 2:
        raise VerdictLedgerError("assessment schema_version must be 2")
    if "todos" in data:
        raise VerdictLedgerError(
            "assessment schema v2 uses plan_todos and task_todos instead of todos"
        )

    criteria = tuple(
        ReviewCriterionAssessment(
            id=_string(row.get("id"), f"criteria[{index}].id"),
            assessment=_assessment(
                row.get("assessment"), f"criteria[{index}].assessment"
            ),
            evidence=_string_list(
                row.get("evidence", []), f"criteria[{index}].evidence"
            ),
        )
        for index, value in enumerate(_rows(data, "criteria"))
        for row in [_mapping(value, f"criteria[{index}]")]
    )
    plan_todos = tuple(
        ReviewPlanTodoAssessment(
            id=_string(row.get("id"), f"plan_todos[{index}].id"),
            assessment=_assessment(
                row.get("assessment"), f"plan_todos[{index}].assessment"
            ),
            evidence=_string_list(
                row.get("evidence", []), f"plan_todos[{index}].evidence"
            ),
        )
        for index, value in enumerate(_rows(data, "plan_todos"))
        for row in [_mapping(value, f"plan_todos[{index}]")]
    )
    task_todos = tuple(
        ReviewTaskTodoAssessment(
            id=_string(row.get("id"), f"task_todos[{index}].id"),
            claimed_status=_optional_string(
                row.get("claimed_status"), f"task_todos[{index}].claimed_status"
            ),
            assessment=_assessment(
                row.get("assessment"), f"task_todos[{index}].assessment"
            ),
            evidence=_string_list(
                row.get("evidence", []), f"task_todos[{index}].evidence"
            ),
        )
        for index, value in enumerate(_rows(data, "task_todos"))
        for row in [_mapping(value, f"task_todos[{index}]")]
    )

    findings_list: list[ReviewFinding] = []
    for index, finding_value in enumerate(_rows(data, "findings")):
        row = _mapping(finding_value, f"findings[{index}]")
        severity = _string(row.get("severity"), f"findings[{index}].severity")
        if severity not in _SEVERITIES:
            raise VerdictLedgerError(
                f"assessment findings[{index}].severity has "
                f"unsupported value {severity!r}"
            )
        findings_list.append(
            ReviewFinding(
                id=_string(row.get("id"), f"findings[{index}].id"),
                severity=cast(FindingSeverity, severity),
                title=_string(row.get("title"), f"findings[{index}].title"),
                location=_string(row.get("location"), f"findings[{index}].location"),
                scenario=_string(row.get("scenario"), f"findings[{index}].scenario"),
                impact=_string(row.get("impact"), f"findings[{index}].impact"),
                required_correction=_string(
                    row.get("required_correction"),
                    f"findings[{index}].required_correction",
                ),
                validation=_string_list(
                    row.get("validation", []), f"findings[{index}].validation"
                ),
            )
        )

    validation_list: list[ReviewValidation] = []
    for index, validation_value in enumerate(_rows(data, "validation")):
        row = _mapping(validation_value, f"validation[{index}]")
        result = _string(row.get("result"), f"validation[{index}].result")
        if result not in _VALIDATION_RESULTS:
            raise VerdictLedgerError(
                f"assessment validation[{index}].result has "
                f"unsupported value {result!r}"
            )
        validation_list.append(
            ReviewValidation(
                command=_string(row.get("command"), f"validation[{index}].command"),
                result=cast(ValidationResult, result),
            )
        )

    _require_unique(tuple(item.id for item in criteria), "criteria")
    _require_unique(tuple(item.id for item in plan_todos), "plan_todos")
    _require_unique(tuple(item.id for item in task_todos), "task_todos")
    _require_unique(tuple(item.id for item in findings_list), "findings")
    _require_unique(tuple(item.command for item in validation_list), "validation")
    return ReviewAssessment(
        schema_version=2,
        criteria=criteria,
        plan_todos=plan_todos,
        task_todos=task_todos,
        findings=tuple(findings_list),
        validation=tuple(validation_list),
    )


def validate_review_assessment(
    assessment: ReviewAssessment, goal: GoalContract
) -> ReviewAssessment:
    known_criteria = {item.id for item in goal.criteria}
    unknown_criteria = {item.id for item in assessment.criteria} - known_criteria
    if unknown_criteria:
        raise VerdictLedgerError(
            "assessment criteria reference unknown pinned goal ID: "
            f"{min(unknown_criteria)}"
        )

    known_plan_todos = {item.id for item in goal.todos}
    unknown_plan_todos = {item.id for item in assessment.plan_todos} - known_plan_todos
    if unknown_plan_todos:
        raise VerdictLedgerError(
            "assessment plan_todos reference unknown pinned plan todo: "
            f"{min(unknown_plan_todos)}"
        )

    task_todos = {item.id: item for item in goal.task_todos}
    normalized_task_todos: list[ReviewTaskTodoAssessment] = []
    for item in assessment.task_todos:
        pinned = task_todos.get(item.id)
        if pinned is None:
            raise VerdictLedgerError(
                f"assessment task_todos reference unknown pinned task todo: {item.id}"
            )
        if (
            item.claimed_status is not None
            and item.claimed_status != pinned.claimed_status
        ):
            raise VerdictLedgerError(
                f"assessment task_todos[{item.id}].claimed_status does not match "
                "the pinned task claim"
            )
        normalized_task_todos.append(
            ReviewTaskTodoAssessment(
                id=item.id,
                claimed_status=pinned.claimed_status,
                assessment=item.assessment,
                evidence=item.evidence,
            )
        )

    return ReviewAssessment(
        schema_version=2,
        criteria=assessment.criteria,
        plan_todos=assessment.plan_todos,
        task_todos=tuple(normalized_task_todos),
        findings=assessment.findings,
        validation=assessment.validation,
    )


def serialize_review_assessment(
    assessment: ReviewAssessment,
    *,
    review_ref: str,
    version: int,
    verdict: str,
    context_ref: str,
) -> dict[str, object]:
    return {
        "review_ref": review_ref,
        "version": version,
        "verdict": verdict,
        "context_ref": context_ref,
        **asdict(assessment),
    }
