from __future__ import annotations

import builtins
from pathlib import Path
from typing import Any

import pytest

from verdictledger.errors import VerdictLedgerError
from verdictledger.taskledger_adapter import resolve_task_goal


def _task_payload(*, accepted_version: int | None = 3) -> dict[str, object]:
    return {
        "task": {
            "id": "task-0001",
            "task_uuid": "task-uuid-1",
            "title": "Review redesign",
            "status_stage": "implementing",
            "accepted_plan_version": accepted_version,
            "latest_plan_version": 4,
            "todos": [
                {
                    "id": "todo-0001",
                    "source_plan_id": "plan-0003",
                    "text": "Implement the requirement.",
                    "status": "done",
                    "mandatory": True,
                    "evidence": ["test passed"],
                },
                {
                    "id": "todo-extra",
                    "source_plan_id": "plan-0003",
                    "text": "Additional implementation claim.",
                    "status": "open",
                    "mandatory": False,
                    "evidence": [],
                },
            ],
        }
    }


def _plan_payload(version: int, status: str) -> dict[str, object]:
    return {
        "plan": {
            "plan_id": f"plan-{version:04d}",
            "plan_version": version,
            "status": status,
            "approved_plan_hash": (
                f"sha256:plan-{version}" if status == "accepted" else None
            ),
            "goal": f"Implement plan {version}.",
            "criteria": [
                {"id": "AC-1", "text": "Mandatory behavior.", "mandatory": True},
                {"id": "AC-2", "text": "Optional behavior.", "mandatory": False},
            ],
            "todos": [
                {
                    "id": "plan-todo-0001",
                    "text": "Implement the requirement.",
                    "mandatory": True,
                },
                {
                    "id": "plan-todo-0002",
                    "text": "Add the optional behavior.",
                    "mandatory": False,
                },
            ],
            "files": ["verdictledger/storage.py"],
            "test_commands": ["pytest tests/test_storage.py"],
            "expected_outputs": ["external review data"],
        }
    }


class FakeTaskApi:
    def __init__(self, task_payload: dict[str, object]) -> None:
        self.task_payload = task_payload
        self.active_requested = False
        self.task_refs: list[str] = []

    def show_task(self, _root: Path, task_ref: str) -> dict[str, object]:
        self.task_refs.append(task_ref)
        return self.task_payload

    def show_active_task(self, _root: Path) -> dict[str, object]:
        self.active_requested = True
        return self.task_payload


class FakePlanApi:
    def __init__(self) -> None:
        self.versions: list[int] = []

    def show_plan(
        self, _root: Path, _task_ref: str, *, version: int
    ) -> dict[str, object]:
        self.versions.append(version)
        return _plan_payload(version, "accepted" if version == 3 else "proposed")


def _install_fake_api(
    monkeypatch: pytest.MonkeyPatch, *, accepted_version: int | None = 3
) -> tuple[FakeTaskApi, FakePlanApi]:
    from verdictledger import taskledger_adapter

    task_api = FakeTaskApi(_task_payload(accepted_version=accepted_version))
    plan_api = FakePlanApi()
    monkeypatch.setattr(
        taskledger_adapter, "_load_taskledger_api", lambda: (task_api, plan_api)
    )
    return task_api, plan_api


def test_task_goal_defaults_to_accepted_plan_and_captures_claims(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    task_api, plan_api = _install_fake_api(monkeypatch)

    goal = resolve_task_goal(tmp_path, "task-0001")

    assert plan_api.versions == [3]
    assert task_api.task_refs == ["task-0001"]
    assert goal.source == "taskledger"
    assert goal.task_ref == "task-0001"
    assert goal.task_uuid == "task-uuid-1"
    assert goal.task_status == "implementing"
    assert (goal.plan_id, goal.plan_version, goal.plan_hash) == (
        "plan-0003",
        3,
        "sha256:plan-3",
    )
    assert goal.goal == "Implement plan 3."
    assert goal.criteria[0].mandatory is True
    assert goal.criteria[1].mandatory is False
    assert goal.todos[0].id == "plan-todo-0001"
    assert goal.todos[0].mandatory is True
    assert goal.task_todos[0].id == "todo-0001"
    assert goal.task_todos[0].claimed_status == "done"
    assert goal.task_todos[0].claimed_evidence == ("test passed",)
    assert goal.task_todos[0].source_plan_id == "plan-0003"
    assert goal.task_todos[1].id == "todo-extra"
    assert goal.task_todos[1].claimed_status == "open"
    assert goal.files == ("verdictledger/storage.py",)
    assert goal.test_commands == ("pytest tests/test_storage.py",)
    assert goal.expected_outputs == ("external review data",)


def test_task_goal_uses_only_explicit_plan_overrides(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _task_api, plan_api = _install_fake_api(monkeypatch)

    latest = resolve_task_goal(tmp_path, "task-0001", use_latest_plan=True)
    explicit = resolve_task_goal(tmp_path, "task-0001", plan_version=4)

    assert plan_api.versions == [4, 4]
    assert latest.plan_version == 4
    assert latest.plan_hash is not None
    assert latest.plan_hash.startswith("sha256:")
    assert latest.plan_hash != "sha256:plan-4"
    assert explicit.plan_version == 4


def test_task_goal_requires_accepted_plan_unless_overridden(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _task_api, plan_api = _install_fake_api(monkeypatch, accepted_version=None)

    with pytest.raises(VerdictLedgerError, match="has no accepted plan"):
        resolve_task_goal(tmp_path, "task-0001")

    goal = resolve_task_goal(tmp_path, "task-0001", use_latest_plan=True)
    assert goal.plan_version == 4
    assert plan_api.versions == [4]


def test_active_task_uses_taskledger_active_task_api(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    task_api, _plan_api = _install_fake_api(monkeypatch)

    goal = resolve_task_goal(tmp_path, "active")

    assert task_api.active_requested is True
    assert goal.task_ref == "task-0001"


def test_active_task_reports_actionable_error_when_none_is_set(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    task_api, _plan_api = _install_fake_api(monkeypatch)

    class NoActiveTask(Exception):
        pass

    def no_active_task(_root: Path) -> dict[str, object]:
        raise NoActiveTask()

    monkeypatch.setattr(task_api, "show_active_task", no_active_task)

    with pytest.raises(
        VerdictLedgerError,
        match=r"Taskledger has no active task; pass --task <task-ref>",
    ):
        resolve_task_goal(tmp_path, "active")


def test_task_goal_reports_missing_optional_taskledger_dependency(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    original_import = builtins.__import__

    def import_without_taskledger(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("taskledger"):
            raise ImportError("Taskledger deliberately unavailable")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_without_taskledger)

    with pytest.raises(VerdictLedgerError, match="Taskledger is not installed"):
        resolve_task_goal(tmp_path, "task-0001")
