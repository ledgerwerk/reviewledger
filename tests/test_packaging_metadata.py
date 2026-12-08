from __future__ import annotations

from pathlib import Path

from tomlkit import parse


def test_taskledger_is_an_optional_extra() -> None:
    project = parse(
        (Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]
    dependencies = [str(dependency) for dependency in project["dependencies"]]
    taskledger_extra = project["optional-dependencies"]["taskledger"]

    has_taskledger_requirement = any(
        dependency.lower().startswith("taskledger") for dependency in dependencies
    )
    assert not has_taskledger_requirement
    assert [str(dependency) for dependency in taskledger_extra] == ["taskledger"]
