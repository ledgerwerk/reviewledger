from __future__ import annotations

import json
from pathlib import Path

from reviewledger.git import capture_revision, capture_worktree
from reviewledger.project import initialize_project, load_project_paths
from reviewledger.storage import ArtifactStore

from .conftest import git


def test_initialize_registers_schema3_storage(git_repo: Path) -> None:
    paths = initialize_project(git_repo)

    assert paths.manifest_path.is_file()
    assert paths.config_path.is_file()
    assert (paths.data_path / ".ledger-project.toml").is_file()
    assert load_project_paths(git_repo).data_path == paths.data_path
    manifest = paths.manifest_path.read_text(encoding="utf-8")
    assert "[ledgers.reviewledger.mounts.data]" in manifest
    assert 'storage = "project"' in manifest


def test_revision_context_ingests_request_refs_and_patch(git_repo: Path) -> None:
    initialize_project(git_repo)
    (git_repo / "app.py").write_text("def value():\n    return 2\n", encoding="utf-8")
    (git_repo / "test_app.py").write_text(
        "from app import value\n\ndef test_value():\n    assert value() == 2\n",
        encoding="utf-8",
    )
    git(git_repo, "add", ".")
    git(git_repo, "commit", "-m", "implement plan")
    revision = git(git_repo, "rev-parse", "HEAD")

    paths = load_project_paths(git_repo)
    store = ArtifactStore(paths.data_path)
    context_ref = store.create_context_from_capture(
        capture=capture_revision(git_repo, revision),
        request="Do the changes fulfill plan.md?",
        reference_files=[git_repo / "plan.md"],
    )
    bundle = store.context_bundle(context_ref)

    assert bundle["context"]["target"]["target"] == revision
    assert Path(bundle["paths"]["request"]).read_text(encoding="utf-8") == (
        "Do the changes fulfill plan.md?"
    )
    assert "Change value to 2" in Path(bundle["paths"]["references"][0]).read_text(
        encoding="utf-8"
    )
    assert "return 2" in Path(bundle["paths"]["patch"]).read_text(encoding="utf-8")


def test_worktree_capture_includes_untracked_file_bytes(git_repo: Path) -> None:
    initialize_project(git_repo)
    (git_repo / "app.py").write_text("def value():\n    return 3\n", encoding="utf-8")
    (git_repo / "new.bin").write_bytes(b"\x00review\xff")

    paths = load_project_paths(git_repo)
    capture = capture_worktree(git_repo, exclude_paths=(paths.data_path,))
    store = ArtifactStore(paths.data_path)
    context_ref = store.create_context_from_capture(
        capture=capture,
        request="Review local changes.",
    )
    context = store.context(context_ref)
    change_id = str(context["change_ref"]).split(":", 1)[1]
    change_dir = paths.data_path / "changes" / change_id

    assert "app.py" in capture.status
    assert any(item.relative_path == "new.bin" for item in capture.untracked_files)
    assert (change_dir / "untracked" / "new.bin").read_bytes() == b"\x00review\xff"


def test_review_revisions_are_append_only(git_repo: Path) -> None:
    initialize_project(git_repo)
    paths = load_project_paths(git_repo)
    capture = capture_worktree(git_repo, exclude_paths=(paths.data_path,))
    store = ArtifactStore(paths.data_path)
    context1 = store.create_context_from_capture(
        capture=capture,
        request="Can this be accepted?",
        reference_files=[git_repo / "plan.md"],
    )
    review_ref, version1, path1 = store.create_review(
        context_ref=context1,
        verdict="request-changes",
        body="## Decision\n\nA regression test is missing.",
    )
    context2 = store.create_context(
        change_ref=str(store.context(context1)["change_ref"]),
        request="Check only whether the implementation matches the first plan item.",
        reference_files=[git_repo / "plan.md"],
        repository_root=git_repo,
        based_on_review=f"{review_ref}@v1",
    )
    same_ref, version2, path2 = store.create_review(
        context_ref=context2,
        verdict="needs-review",
        body=(
            "## Decision\n\nThe implementation item is satisfied; "
            "tests remain out of scope."
        ),
        review_ref=review_ref,
    )

    assert same_ref == review_ref
    assert (version1, version2) == (1, 2)
    assert path1.is_file() and path2.is_file()
    assert path1.read_text(encoding="utf-8") != path2.read_text(encoding="utf-8")
    index = json.loads((path1.parent / "index.json").read_text(encoding="utf-8"))
    assert index["latest_version"] == 2
    assert len(index["versions"]) == 2


def test_revision_capture_accepts_explicit_pr_base(git_repo: Path) -> None:
    base = git(git_repo, "rev-parse", "HEAD")
    (git_repo / "app.py").write_text(
        "def value():\n    return 2\n", encoding="utf-8"
    )
    git(git_repo, "add", "app.py")
    git(git_repo, "commit", "-m", "change implementation")
    (git_repo / "test_app.py").write_text(
        "from app import value\n\ndef test_value():\n    assert value() == 2\n",
        encoding="utf-8",
    )
    git(git_repo, "add", "test_app.py")
    git(git_repo, "commit", "-m", "add test")
    head = git(git_repo, "rev-parse", "HEAD")

    capture = capture_revision(git_repo, head, base_revision=base)

    assert capture.base == base
    assert "return 2" in capture.patch
    assert "test_value" in capture.patch
