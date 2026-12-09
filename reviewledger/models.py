"""Immutable values shared by Git capture and storage."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

TargetKind = Literal["revision", "range", "branch", "worktree"]
Verdict = Literal["accept", "request-changes", "blocked", "needs-review"]
AssessmentStatus = Literal["satisfied", "not_satisfied", "unclear", "not_assessed"]
ValidationResult = Literal["passed", "failed", "not_run"]
FindingSeverity = Literal["P0", "P1", "P2", "P3"]
GoalSource = Literal["taskledger", "inline", "file", "generic"]


@dataclass(frozen=True)
class GoalCriterion:
    id: str
    text: str
    mandatory: bool = True


@dataclass(frozen=True)
class GoalTodo:
    id: str
    text: str
    mandatory: bool = False


@dataclass(frozen=True)
class GoalTaskTodo:
    id: str
    text: str
    claimed_status: str | None = None
    mandatory: bool = False
    claimed_evidence: tuple[str, ...] = ()
    source_plan_id: str | None = None


@dataclass(frozen=True)
class GoalContract:
    source: GoalSource
    title: str | None
    goal: str | None
    criteria: tuple[GoalCriterion, ...]
    todos: tuple[GoalTodo, ...]
    files: tuple[str, ...]
    test_commands: tuple[str, ...]
    expected_outputs: tuple[str, ...]
    task_ref: str | None = None
    task_uuid: str | None = None
    task_status: str | None = None
    plan_id: str | None = None
    plan_version: int | None = None
    plan_hash: str | None = None
    task_todos: tuple[GoalTaskTodo, ...] = ()


@dataclass(frozen=True)
class ReviewerMetadata:
    run_label: str | None = None
    provider: str | None = None
    model: str | None = None
    reasoning_effort: str | None = None
    harness: str | None = None
    session_id: str | None = None
    skill_sha256: str | None = None
    harness_version: str | None = None
    duration_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None


@dataclass(frozen=True)
class ReviewCriterionAssessment:
    id: str
    assessment: AssessmentStatus
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReviewPlanTodoAssessment:
    id: str
    assessment: AssessmentStatus
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReviewTaskTodoAssessment:
    id: str
    claimed_status: str | None
    assessment: AssessmentStatus
    evidence: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReviewFinding:
    id: str
    severity: FindingSeverity
    title: str
    location: str
    scenario: str
    impact: str
    required_correction: str
    validation: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReviewValidation:
    command: str
    result: ValidationResult


@dataclass(frozen=True)
class ReviewAssessment:
    schema_version: int = 2
    criteria: tuple[ReviewCriterionAssessment, ...] = ()
    plan_todos: tuple[ReviewPlanTodoAssessment, ...] = ()
    task_todos: tuple[ReviewTaskTodoAssessment, ...] = ()
    findings: tuple[ReviewFinding, ...] = ()
    validation: tuple[ReviewValidation, ...] = ()


@dataclass(frozen=True)
class CapturedFile:
    """One untracked file captured with a worktree snapshot."""

    relative_path: str
    content: bytes
    is_symlink: bool = False


@dataclass(frozen=True)
class ChangeCapture:
    """A reproducible description of one Git change target."""

    kind: TargetKind
    repository_root: Path
    target: str
    base: str | None
    head: str | None
    patch: str
    status: str
    changed_files: tuple[str, ...]
    untracked_files: tuple[CapturedFile, ...] = ()
    author: str | None = None
    authored_at: str | None = None
    subject: str | None = None
    base_ref: str | None = None
    head_ref: str | None = None
    merge_base: str | None = None
    captured_head: str | None = None
    stat: str = ""
    commits: str = ""


@dataclass(frozen=True)
class GitTarget:
    """Immutable Git identity for a reviewed target."""

    kind: TargetKind
    selector: str
    base_ref: str | None
    head_ref: str | None
    base: str | None
    head: str
    merge_base: str | None = None
    captured_head: str | None = None

    @classmethod
    def from_capture(cls, capture: ChangeCapture) -> GitTarget:
        if capture.head is None:
            raise ValueError("a Git target must have a resolved head SHA")
        return cls(
            kind=capture.kind,
            selector=capture.target,
            base_ref=capture.base_ref,
            head_ref=capture.head_ref,
            base=capture.base,
            head=capture.head,
            merge_base=capture.merge_base,
            captured_head=capture.captured_head,
        )


@dataclass(frozen=True)
class ReferenceDescriptor:
    """Immutable provenance or snapshot location for a review reference."""

    kind: Literal["git-blob", "snapshot"]
    path: str
    commit: str | None = None
    blob: str | None = None
    snapshot_path: str | None = None
    sha256: str | None = None
    size_bytes: int | None = None


@dataclass(frozen=True)
class WorktreeSnapshotDescriptor:
    """Identity and integrity metadata for an immutable worktree snapshot."""

    ref: str
    captured_head: str
    patch_sha256: str
    files: tuple[ReferenceDescriptor, ...]
