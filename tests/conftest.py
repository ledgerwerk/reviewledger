from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from verdictledger.baseline import baseline_template
from verdictledger.git import repository_head
from verdictledger.project import load_project_paths
from verdictledger.storage import ArtifactStore


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "project"
    repo.mkdir()
    git(repo, "init")
    git(repo, "config", "core.autocrlf", "false")
    git(repo, "config", "user.email", "review@example.invalid")
    git(repo, "config", "user.name", "Review Test")
    (repo / "app.py").write_bytes(b"def value():\n    return 1\n")
    (repo / "plan.md").write_bytes(
        b"# Plan\n\n- Change value to 2.\n- Add a regression test.\n"
    )
    git(repo, "add", ".")
    git(repo, "commit", "-m", "initial")
    return repo


def seed_active_baseline(repository: Path) -> ArtifactStore:
    paths = load_project_paths(repository)
    store = ArtifactStore(paths.data_path)
    if store.active_baseline_ref() is None:
        store.create_baseline(
            request="Use the test review policy.",
            source_files=[],
            body=baseline_template(),
            repository_root=repository,
            repository_head=repository_head(repository),
        )
    return store
