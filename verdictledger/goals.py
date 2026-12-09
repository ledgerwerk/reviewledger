"""Normalize standalone review goals and their durable representation."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import cast

from verdictledger.errors import VerdictLedgerError
from verdictledger.models import (
    GoalContract,
    GoalCriterion,
    GoalSource,
    GoalTaskTodo,
    GoalTodo,
)


def _text_contract(source: GoalSource, text: str) -> GoalContract:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        raise VerdictLedgerError("a goal must not be empty")
    return GoalContract(
        source=source,
        title=None,
        goal=normalized,
        criteria=(),
        todos=(),
        files=(),
        test_commands=(),
        expected_outputs=(),
    )


def generic_goal_contract() -> GoalContract:
    return GoalContract(
        source="generic",
        title=None,
        goal=None,
        criteria=(),
        todos=(),
        files=(),
        test_commands=(),
        expected_outputs=(),
    )


def resolve_goal_contract(
    *,
    inline: str | None = None,
    goal_file: str | Path | None = None,
    generic: bool = False,
) -> GoalContract:
    selected = sum((inline is not None, goal_file is not None, generic))
    if selected > 1:
        raise VerdictLedgerError("choose only one of --goal, --goal-file, or --generic")
    if selected == 0:
        raise VerdictLedgerError("choose one of --goal, --goal-file, or --generic")
    if inline is not None:
        return _text_contract("inline", inline)
    if goal_file is not None:
        path = Path(goal_file)
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise VerdictLedgerError(f"unable to read goal file {path}: {exc}") from exc
        return _text_contract("file", text)
    return generic_goal_contract()


def serialize_goal_contract(goal: GoalContract) -> dict[str, object]:
    return {
        "source": goal.source,
        "title": goal.title,
        "goal": goal.goal,
        "criteria": [
            {"id": item.id, "text": item.text, "mandatory": item.mandatory}
            for item in goal.criteria
        ],
        "todos": [
            {
                "id": item.id,
                "text": item.text,
                "mandatory": item.mandatory,
            }
            for item in goal.todos
        ],
        "task_todos": [
            {
                "id": item.id,
                "text": item.text,
                "claimed_status": item.claimed_status,
                "mandatory": item.mandatory,
                "claimed_evidence": list(item.claimed_evidence),
                "source_plan_id": item.source_plan_id,
            }
            for item in goal.task_todos
        ],
        "files": list(goal.files),
        "test_commands": list(goal.test_commands),
        "expected_outputs": list(goal.expected_outputs),
        "task_ref": goal.task_ref,
        "task_uuid": goal.task_uuid,
        "task_status": goal.task_status,
        "plan_id": goal.plan_id,
        "plan_version": goal.plan_version,
        "plan_hash": goal.plan_hash,
    }


def deserialize_goal_contract(value: Mapping[str, object]) -> GoalContract:
    criteria = cast(list[dict[str, object]], value["criteria"])
    todos = cast(list[dict[str, object]], value["todos"])
    task_todos = cast(list[dict[str, object]], value["task_todos"])
    return GoalContract(
        source=cast(GoalSource, value["source"]),
        title=cast(str | None, value["title"]),
        goal=cast(str | None, value["goal"]),
        criteria=tuple(
            GoalCriterion(
                id=str(item["id"]),
                text=str(item["text"]),
                mandatory=bool(item["mandatory"]),
            )
            for item in criteria
        ),
        todos=tuple(
            GoalTodo(
                id=str(item["id"]),
                text=str(item["text"]),
                mandatory=bool(item["mandatory"]),
            )
            for item in todos
        ),
        task_todos=tuple(
            GoalTaskTodo(
                id=str(item["id"]),
                text=str(item["text"]),
                claimed_status=cast(str | None, item["claimed_status"]),
                mandatory=bool(item["mandatory"]),
                claimed_evidence=tuple(cast(list[str], item["claimed_evidence"])),
                source_plan_id=cast(str | None, item["source_plan_id"]),
            )
            for item in task_todos
        ),
        files=tuple(cast(list[str], value["files"])),
        test_commands=tuple(cast(list[str], value["test_commands"])),
        expected_outputs=tuple(cast(list[str], value["expected_outputs"])),
        task_ref=cast(str | None, value["task_ref"]),
        task_uuid=cast(str | None, value["task_uuid"]),
        task_status=cast(str | None, value["task_status"]),
        plan_id=cast(str | None, value["plan_id"]),
        plan_version=cast(int | None, value["plan_version"]),
        plan_hash=cast(str | None, value["plan_hash"]),
    )
