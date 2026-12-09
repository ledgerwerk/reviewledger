from __future__ import annotations

from pathlib import Path

import pytest

from verdictledger.errors import VerdictLedgerError
from verdictledger.goals import (
    deserialize_goal_contract,
    resolve_goal_contract,
    serialize_goal_contract,
)
from verdictledger.models import GoalContract, GoalCriterion, GoalTaskTodo, GoalTodo


def test_inline_goal_is_normalized_and_round_trips() -> None:
    goal = resolve_goal_contract(inline="  Implement the change.\r\n  Verify it.  ")

    assert goal.source == "inline"
    assert goal.goal == "Implement the change.\n  Verify it."
    assert deserialize_goal_contract(serialize_goal_contract(goal)) == goal


def test_goal_file_is_read_as_a_text_contract(tmp_path: Path) -> None:
    path = tmp_path / "goal.md"
    path.write_bytes(b"  Keep the goal external.\r\n")

    goal = resolve_goal_contract(goal_file=path)

    assert goal.source == "file"
    assert goal.goal == "Keep the goal external."


def test_generic_goal_has_no_task_contract() -> None:
    goal = resolve_goal_contract(generic=True)

    assert goal.source == "generic"
    assert goal.goal is None
    assert goal.criteria == ()
    assert goal.todos == ()


def test_goal_source_validation_rejects_conflicts_and_empty_goals(
    tmp_path: Path,
) -> None:
    with pytest.raises(VerdictLedgerError, match="choose only one"):
        resolve_goal_contract(inline="Goal", generic=True)

    with pytest.raises(VerdictLedgerError, match="choose one"):
        resolve_goal_contract()
    with pytest.raises(VerdictLedgerError, match="must not be empty"):
        resolve_goal_contract(inline=" \n ")

    empty_file = tmp_path / "empty.md"
    empty_file.write_text("\n", encoding="utf-8")
    with pytest.raises(VerdictLedgerError, match="must not be empty"):
        resolve_goal_contract(goal_file=empty_file)


def test_structured_goal_models_serialize_all_criteria_and_claims() -> None:
    goal = GoalContract(
        source="taskledger",
        title="Storage redesign",
        goal="Move durable data externally.",
        criteria=(GoalCriterion("AC-1", "No repo-local data."),),
        todos=(
            GoalTodo(
                "plan-todo-0001",
                "Update storage.",
                mandatory=True,
            ),
        ),
        task_todos=(
            GoalTaskTodo(
                "todo-0001",
                "Update storage.",
                claimed_status="done",
                mandatory=True,
                claimed_evidence=("check-1",),
                source_plan_id="plan-0002",
            ),
        ),
        files=("verdictledger/storage.py",),
        test_commands=("pytest tests/test_storage.py",),
        expected_outputs=("external data mount",),
        task_ref="task-0001",
        task_uuid="uuid-1",
        task_status="done",
        plan_id="plan-0002",
        plan_version=2,
        plan_hash="sha256:abc",
    )

    serialized = serialize_goal_contract(goal)

    assert serialized["criteria"] == [
        {"id": "AC-1", "text": "No repo-local data.", "mandatory": True}
    ]
    assert serialized["todos"][0] == {
        "id": "plan-todo-0001",
        "text": "Update storage.",
        "mandatory": True,
    }
    assert serialized["task_todos"][0]["claimed_evidence"] == ["check-1"]
    assert deserialize_goal_contract(serialized) == goal
