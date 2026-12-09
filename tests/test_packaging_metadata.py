from __future__ import annotations

import os
import tarfile
import zipfile
from email.parser import Parser
from pathlib import Path

import pytest
from tomlkit import parse

ROOT = Path(__file__).parents[1]
PROJECT = parse((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_taskledger_is_bounded_and_optional() -> None:
    project = PROJECT["project"]
    dependencies = [str(dependency) for dependency in project["dependencies"]]
    taskledger_extra = project["optional-dependencies"]["taskledger"]

    has_taskledger_requirement = any(
        dependency.lower().startswith("taskledger") for dependency in dependencies
    )
    assert not has_taskledger_requirement
    assert [str(dependency) for dependency in taskledger_extra] == [
        "taskledger>=0.8.6,<0.9"
    ]


def test_release_and_documentation_tools_are_in_optional_extras() -> None:
    extras = PROJECT["project"]["optional-dependencies"]
    dev_packages = {str(item) for item in extras["dev"]}
    assert "build" in dev_packages
    assert any(item.startswith("twine>=7.0.0") for item in dev_packages)
    assert {str(item) for item in extras["docs"]} == {
        "sphinx>=7.0.0",
        "sphinx-rtd-theme>=1.3.0",
        "myst-parser>=2.0.0",
    }


def test_skill_and_documentation_are_configured_for_distributions() -> None:
    targets = PROJECT["tool"]["hatch"]["build"]["targets"]
    wheel_include = targets["wheel"]["force-include"]
    sdist = targets["sdist"]

    assert (
        wheel_include["skills/verdictledger/SKILL.md"]
        == "verdictledger/skills/verdictledger/SKILL.md"
    )
    assert "/docs" in sdist["include"]
    assert "/skills/verdictledger/SKILL.md" in sdist["include"]
    assert "/CHANGELOG.md" not in sdist["include"]
    assert "/docs/_build" in sdist["exclude"]


def test_built_wheel_and_sdist_contain_release_files() -> None:
    artifact_dir_value = os.environ.get("VERDICTLEDGER_DIST_DIR")
    if artifact_dir_value is None:
        pytest.skip("set VERDICTLEDGER_DIST_DIR to inspect built artifacts")

    artifact_dir = Path(artifact_dir_value)
    wheels = list(artifact_dir.glob("verdictledger-*.whl"))
    sdists = list(artifact_dir.glob("verdictledger-*.tar.gz"))
    assert len(wheels) == 1
    assert len(sdists) == 1

    with zipfile.ZipFile(wheels[0]) as wheel:
        members = set(wheel.namelist())
        assert "verdictledger/py.typed" in members
        assert "verdictledger/cli.py" in members
        assert "verdictledger/assessments.py" in members
        assert "verdictledger/skills/verdictledger/SKILL.md" in members
        metadata_paths = [
            name for name in members if name.endswith(".dist-info/METADATA")
        ]
        license_paths = [
            name for name in members if name.endswith(".dist-info/licenses/LICENSE")
        ]
        assert len(metadata_paths) == 1
        assert len(license_paths) == 1
        metadata = Parser().parsestr(wheel.read(metadata_paths[0]).decode("utf-8"))
        assert metadata["Name"] == "verdictledger"
        assert metadata["Version"]
        assert metadata["Version"] in wheels[0].name
        assert "LICENSE" in metadata.get_all("License-File", [])

    with tarfile.open(sdists[0], "r:gz") as sdist:
        members = [member.name for member in sdist.getmembers() if member.isfile()]
        roots = {name.split("/", maxsplit=1)[0] for name in members}
        assert len(roots) == 1
        relative_members = {
            name.split("/", maxsplit=1)[1] for name in members if "/" in name
        }
        assert {
            "README.md",
            "LICENSE",
            "docs/changelog.md",
            "pyproject.toml",
            "verdictledger/py.typed",
            "skills/verdictledger/SKILL.md",
            "docs/index.md",
            "docs/comparisons.md",
            "tests/test_packaging_metadata.py",
        } <= relative_members
        assert not any(name.startswith("docs/_build/") for name in relative_members)
