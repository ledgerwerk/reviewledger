"""Optional normalization of Taskledger task and accepted-plan payloads."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from importlib import import_module
from pathlib import Path
from typing import Any

from reviewledger.errors import ReviewLedgerError
from reviewledger.models import GoalContract, GoalCriterion, GoalTodo


def _load_taskledger_api() -> tuple[Any, Any]:
    try:
        tasks = import_module("taskledger.api.tasks")
        plans = import_module("taskledger.api.plans")
    except ImportError as exc:
        raise ReviewLedgerError(
            "Task integration was requested, but Taskledger is not installed; "
            "install the optional reviewledger Taskledger integration."
        ) from exc
    return tasks, plans


def _mapping(value: object, label: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise ReviewLedgerError(f"Taskledger returned an invalid {label} payload")
    return value


def _items(value: object, label: str) -> list[Mapping[str, object]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ReviewLedgerError(f"Taskledger returned invalid {label}")
    return [_mapping(item, label) for item in value]


def _required_text(data: Mapping[str, object], key: str, label: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ReviewLedgerError(f"Taskledger {label} is missing {key}")
    return value


def _optional_text(data: Mapping[str, object], key: str) -> str | None:
    value = data.get(key)
    return value if isinstance(value, str) else None


def _version(data: Mapping[str, object], key: str) -> int | None:
    value = data.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _plan_hash(plan: Mapping[str, object], *, allow_unapproved: bool) -> str:
    approved_hash = _optional_text(plan, "approved_plan_hash")
    if approved_hash is not None:
        return approved_hash
    if not allow_unapproved:
        raise ReviewLedgerError(
            "Taskledger accepted plan is missing approved_plan_hash"
        )
    fields = (
        "plan_id",
        "plan_version",
        "goal",
        "criteria",
        "todos",
        "files",
        "test_commands",
        "expected_outputs",
        "body",
    )
    content = json.dumps(
        {key: plan.get(key) for key in fields},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return f"sha256:{hashlib.sha256(content.encode('utf-8')).hexdigest()}"


def _string_tuple(value: object, label: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ReviewLedgerError(f"Taskledger returned invalid {label}")
    return tuple(value)


def _claimed_status(todo: Mapping[str, object]) -> str | None:
    status = todo.get("status")
    if isinstance(status, str):
        return status
    if todo.get("done") is True:
        return "done"
    return None


def resolve_task_goal(
    repository_root: Path,
    task_ref: str,
    *,
    plan_version: int | None = None,
    use_latest_plan: bool = False,
) -> GoalContract:
    if plan_version is not None and use_latest_plan:
        raise ReviewLedgerError(
            "choose only one of --plan-version and --use-latest-plan"
        )
    if plan_version is not None and plan_version < 1:
        raise ReviewLedgerError("--plan-version must be greater than zero")

    task_api, plan_api = _load_taskledger_api()
    try:
        task_payload = (
            task_api.show_active_task(repository_root)
            if task_ref == "active"
            else task_api.show_task(repository_root, task_ref)
        )
    except Exception as exc:
        raise ReviewLedgerError(
            f"unable to load Taskledger task {task_ref!r}: {exc}"
        ) from exc

    task = _mapping(_mapping(task_payload, "task").get("task"), "task")
    task_id = _required_text(task, "id", "task")
    accepted_version = _version(task, "accepted_plan_version")
    latest_version = _version(task, "latest_plan_version")
    selected_version: int | None = None
    if plan_version is not None:
        selected_version = plan_version
    elif use_latest_plan:
        selected_version = latest_version
    else:
        selected_version = accepted_version
    if selected_version is None:
        raise ReviewLedgerError(
            f"Taskledger task {task_id} has no accepted plan; pass "
            "--plan-version VERSION or --use-latest-plan to override explicitly"
        )

    try:
        plan_payload = plan_api.show_plan(
            repository_root, task_id, version=selected_version
        )
    except Exception as exc:
        raise ReviewLedgerError(
            f"unable to load Taskledger plan v{selected_version} for {task_id}: {exc}"
        ) from exc

    plan = _mapping(_mapping(plan_payload, "plan").get("plan"), "plan")
    actual_version = _version(plan, "plan_version") or _version(plan, "version")
    if actual_version != selected_version:
        raise ReviewLedgerError(
            f"Taskledger returned plan v{actual_version} when "
            f"v{selected_version} was requested"
        )
    if (
        plan_version is None
        and not use_latest_plan
        and plan.get("status") != "accepted"
    ):
        raise ReviewLedgerError(
            f"Taskledger plan v{selected_version} for {task_id} is not accepted"
        )
    plan_hash = _plan_hash(
        plan,
        allow_unapproved=plan_version is not None or use_latest_plan,
    )
    plan_id = _required_text(plan, "plan_id", "plan")

    criteria = tuple(
        GoalCriterion(
            id=_required_text(item, "id", "acceptance criterion"),
            text=_required_text(item, "text", "acceptance criterion"),
            mandatory=item.get("mandatory", True) is not False,
        )
        for item in _items(plan.get("criteria"), "acceptance criteria")
    )
    current_todos = {
        _required_text(item, "id", "task todo"): item
        for item in _items(task.get("todos"), "task todos")
    }
    planned_todos = _items(plan.get("todos"), "plan todos")
    todos: list[GoalTodo] = []
    planned_ids: set[str] = set()
    for item in planned_todos:
        todo_id = _required_text(item, "id", "plan todo")
        planned_ids.add(todo_id)
        claim = current_todos.get(todo_id)
        todos.append(
            GoalTodo(
                id=todo_id,
                text=_required_text(item, "text", "plan todo"),
                claimed_status=_claimed_status(claim) if claim is not None else None,
                mandatory=bool(item.get("mandatory", False)),
                claimed_evidence=(
                    _string_tuple(claim.get("evidence"), "todo evidence")
                    if claim is not None
                    else ()
                ),
            )
        )
    for todo_id, claim in current_todos.items():
        if todo_id not in planned_ids:
            todos.append(
                GoalTodo(
                    id=todo_id,
                    text=_required_text(claim, "text", "task todo"),
                    claimed_status=_claimed_status(claim),
                    mandatory=bool(claim.get("mandatory", False)),
                    claimed_evidence=_string_tuple(
                        claim.get("evidence"), "todo evidence"
                    ),
                )
            )

    return GoalContract(
        source="taskledger",
        title=_required_text(task, "title", "task"),
        goal=_optional_text(plan, "goal"),
        criteria=criteria,
        todos=tuple(todos),
        files=_string_tuple(plan.get("files"), "plan files"),
        test_commands=_string_tuple(plan.get("test_commands"), "test commands"),
        expected_outputs=_string_tuple(
            plan.get("expected_outputs"), "expected outputs"
        ),
        task_ref=task_id,
        task_uuid=_optional_text(task, "task_uuid"),
        task_status=_optional_text(task, "status_stage")
        or _optional_text(task, "status"),
        plan_id=plan_id,
        plan_version=selected_version,
        plan_hash=plan_hash,
    )
