# Taskledger integration

Taskledger support is optional. Install it with:

```bash
python -m pip install "verdictledger[taskledger]"
```

Verdictledger resolves Taskledger data through its public API. The core package
remains usable without Taskledger.

## Select a task and plan

A context may resolve an explicit task or the active task:

```bash
verdictledger context create \
  --repo . \
  --range 'main...feature/my-change' \
  --task active \
  --request "Review the change against its accepted task." \
  --json
```

Use `--task <task-ref>` to select a specific task. Task-based contexts default
to the accepted plan. `--plan-version <n>` and `--use-latest-plan` explicitly
override that default and require `--task`.

If no active task, requested task, or accepted plan is available, treat that as
an explicit resolution failure. Do not silently downgrade the review to a
generic context. Choose an inline goal, goal file, or `--generic` only when that
is the intended scope.

## Keep requirements and claims separate

The accepted plan contains requirements. Materialized task todos contain
Taskledger claims about execution. Verdictledger exposes them as distinct
`plan-todo-*` and `todo-*` IDs. The Taskledger API does not provide a per-item
link, so do not join records by similar wording or IDs.

Assess each accepted-plan requirement against implementation and evidence.
For each task todo, report its stored claim separately from the review
assessment. A status of `done` is not evidence that the implementation is
correct or complete. General code review remains a separate question from task
compliance.

Structured assessments use separate `plan_todos` and `task_todos` arrays. A
task-todo row may include `claimed_status`; when supplied, it must agree with
the pinned claim. Verdictledger fills it from the pinned context when omitted.
