from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict
from typing import cast

from reviewledger.errors import ReviewLedgerError
from reviewledger.models import (
    AssessmentStatus,
    FindingSeverity,
    ReviewAssessment,
    ReviewCriterionAssessment,
    ReviewFinding,
    ReviewTodoAssessment,
    ReviewValidation,
    ValidationResult,
)

_ASSESSMENTS = {"satisfied", "not_satisfied", "unclear", "not_assessed"}
_SEVERITIES = {"P0", "P1", "P2", "P3"}
_VALIDATION_RESULTS = {"passed", "failed", "not_run"}


def _mapping(value: object, location: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ReviewLedgerError(f"assessment {location} must be an object")
    return cast(Mapping[str, object], value)


def _string(value: object, location: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ReviewLedgerError(f"assessment {location} must be a non-empty string")
    return value


def _string_list(value: object, location: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ReviewLedgerError(f"assessment {location} must be a list of strings")
    return tuple(cast(list[str], value))


def _rows(value: Mapping[str, object], key: str) -> list[object]:
    rows = value.get(key, [])
    if not isinstance(rows, list):
        raise ReviewLedgerError(f"assessment {key} must be a list")
    return rows


def _assessment(value: object, location: str) -> AssessmentStatus:
    result = _string(value, location)
    if result not in _ASSESSMENTS:
        raise ReviewLedgerError(
            f"assessment {location} has unsupported value {result!r}"
        )
    return cast(AssessmentStatus, result)


def parse_review_assessment(value: object) -> ReviewAssessment:
    data = _mapping(value, "document")
    if data.get("schema_version") != 1:
        raise ReviewLedgerError("assessment schema_version must be 1")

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
    todos = tuple(
        ReviewTodoAssessment(
            id=_string(row.get("id"), f"todos[{index}].id"),
            claimed_status=_string(
                row.get("claimed_status"), f"todos[{index}].claimed_status"
            ),
            assessment=_assessment(row.get("assessment"), f"todos[{index}].assessment"),
            evidence=_string_list(row.get("evidence", []), f"todos[{index}].evidence"),
        )
        for index, value in enumerate(_rows(data, "todos"))
        for row in [_mapping(value, f"todos[{index}]")]
    )
    findings_list: list[ReviewFinding] = []
    for index, value in enumerate(_rows(data, "findings")):
        row = _mapping(value, f"findings[{index}]")
        severity = _string(row.get("severity"), f"findings[{index}].severity")
        if severity not in _SEVERITIES:
            raise ReviewLedgerError(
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
    for index, value in enumerate(_rows(data, "validation")):
        row = _mapping(value, f"validation[{index}]")
        result = _string(row.get("result"), f"validation[{index}].result")
        if result not in _VALIDATION_RESULTS:
            raise ReviewLedgerError(
                f"assessment validation[{index}].result has "
                f"unsupported value {result!r}"
            )
        validation_list.append(
            ReviewValidation(
                command=_string(row.get("command"), f"validation[{index}].command"),
                result=cast(ValidationResult, result),
            )
        )

    return ReviewAssessment(
        schema_version=1,
        criteria=criteria,
        todos=todos,
        findings=tuple(findings_list),
        validation=tuple(validation_list),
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
