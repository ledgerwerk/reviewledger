from __future__ import annotations

import uuid
from pathlib import Path
from typing import cast

import pytest
from ledgercore import (
    StorageKind,
    load_ledger_project,
    write_ledger_manifest,
)
from ledgercore.manifest import (
    LedgerProjectManifest,
    LedgerRegistration,
    MountDefinition,
)

from verdictledger.baseline import baseline_template
from verdictledger.errors import (
    VerdictLedgerConfigError,
    VerdictLedgerStorageError,
)
from verdictledger.git import capture_revision, capture_worktree
from verdictledger.goals import generic_goal_contract
from verdictledger.models import GitTarget
from verdictledger.project import initialize_project, load_project_paths
from verdictledger.storage import ArtifactStore

from .conftest import git, seed_active_baseline


def test_initialize_registers_default_external_storage(git_repo: Path) -> None:
    paths = initialize_project(git_repo)

    assert paths.manifest_path.is_file()
    assert paths.config_path.is_file()
    assert (paths.data_path / ".ledger-project.toml").is_file()
    assert paths.config_root == git_repo / ".ledger" / "verdictledger"
    assert paths.cache_path != paths.data_path
    assert not (git_repo / ".verdictledger").exists()
    assert not (git_repo / ".ledger" / "verdictledger" / "data").exists()
    assert load_project_paths(git_repo).data_path == paths.data_path
    assert (git_repo.parent / "ledger" / ".ledger-store.toml").is_file()

    manifest = paths.manifest_path.read_text(encoding="utf-8")
    assert "[ledgers.verdictledger.mounts.data]" in manifest
    assert 'storage = "external"' in manifest
    assert 'root = "../ledger"' in manifest
    assert "[ledgers.verdictledger.mounts.cache]" in manifest
    assert 'storage = "cache"' in manifest


def test_revision_context_references_git_blobs_and_derives_patch(
    git_repo: Path,
) -> None:
    initialize_project(git_repo)
    (git_repo / "app.py").write_text("def value():\n    return 2\n", encoding="utf-8")
    (git_repo / "test_app.py").write_text(
        "from app import value\n\ndef test_value():\n    assert value() == 2\n",
        encoding="utf-8",
    )
    git(git_repo, "add", ".")
    git(git_repo, "commit", "-m", "implement plan")
    revision = git(git_repo, "rev-parse", "HEAD")

    store = seed_active_baseline(git_repo)
    context_ref = store.create_context_from_capture(
        capture=capture_revision(git_repo, revision),
        request="Do the changes fulfill plan.md?",
        goal=generic_goal_contract(),
        reference_files=[git_repo / "plan.md"],
    )
    bundle = store.context_bundle(context_ref)

    assert bundle["context"]["target"]["selector"] == revision
    assert bundle["review_focus"] == "Do the changes fulfill plan.md?"
    descriptor = bundle["reference_descriptors"][0]
    assert descriptor["kind"] == "git-blob"
    assert descriptor["path"] == "plan.md"
    assert descriptor["commit"] == revision
    assert "Change value to 2" in Path(bundle["paths"]["references"][0]).read_text(
        encoding="utf-8"
    )
    assert "return 2" in Path(bundle["paths"]["patch"]).read_text(encoding="utf-8")
    assert not (store.root / "inputs").exists()
    assert "change_ref" not in bundle["context"]
    assert "request_ref" not in bundle["context"]
    assert not (store.root / "changes").exists()


def test_context_creation_requires_a_baseline_before_storing_capture(
    git_repo: Path,
) -> None:
    initialize_project(git_repo)
    paths = load_project_paths(git_repo)
    store = ArtifactStore(paths.data_path)
    capture = capture_worktree(git_repo, exclude_paths=(paths.data_path,))

    with pytest.raises(VerdictLedgerStorageError, match="no active baseline"):
        store.create_context_from_capture(
            capture=capture,
            request="Review without a learned baseline.",
            goal=generic_goal_contract(),
        )

    assert not (paths.data_path / "changes").exists()


def test_context_pins_baseline_across_activation_changes(git_repo: Path) -> None:
    initialize_project(git_repo)
    store = seed_active_baseline(git_repo)
    first_ref = store.active_baseline_ref()
    assert first_ref is not None
    first_path = Path(store.baseline_bundle(first_ref)["path"])
    second_ref = store.create_baseline(
        request="Add another review policy example.",
        source_files=[],
        body=baseline_template() + "\n<!-- revised -->\n",
        repository_root=git_repo,
        repository_head=git(git_repo, "rev-parse", "HEAD"),
        supersedes=first_ref,
        activate=False,
    )
    paths = load_project_paths(git_repo)
    capture = capture_worktree(git_repo, exclude_paths=(paths.data_path,))

    default_context = store.create_context_from_capture(
        capture=capture,
        request="Use the active baseline.",
        goal=generic_goal_contract(),
    )
    explicit_context = store.create_context_from_capture(
        capture=capture,
        request="Use a specifically selected baseline.",
        goal=generic_goal_contract(),
        baseline_ref=second_ref,
    )
    store.activate_baseline(second_ref)

    pinned = store.context_bundle(default_context)
    explicitly_pinned = store.context_bundle(explicit_context)
    assert pinned["context"]["schema_version"] == 5
    assert pinned["baseline_ref"] == first_ref
    assert pinned["paths"]["baseline"] == str(first_path)
    assert explicitly_pinned["baseline_ref"] == second_ref
    assert store.active_baseline_ref() == second_ref


def test_worktree_capture_uses_external_immutable_snapshot(git_repo: Path) -> None:
    initialize_project(git_repo)
    (git_repo / "app.py").write_text("def value():\n    return 3\n", encoding="utf-8")
    (git_repo / "new.bin").write_bytes(b"\x00review\xff")

    store = seed_active_baseline(git_repo)
    paths = load_project_paths(git_repo)
    capture = capture_worktree(git_repo)
    context_ref = store.create_context_from_capture(
        capture=capture,
        request="Review local changes.",
        goal=generic_goal_contract(),
    )
    context = store.context(context_ref)
    snapshot_ref = context["worktree_snapshot_ref"]
    snapshot_id = str(snapshot_ref).split(":", 1)[1]
    snapshot_dir = paths.data_path / "snapshots" / snapshot_id

    assert "app.py" in capture.status
    assert ".ledger/verdictledger" not in capture.status
    assert any(item.relative_path == "new.bin" for item in capture.untracked_files)
    assert (snapshot_dir / "untracked" / "new.bin").read_bytes() == b"\x00review\xff"
    assert not (paths.data_path / "changes").exists()
    assert (snapshot_dir / "status.txt").read_text(encoding="utf-8") == capture.status
    assert (snapshot_dir / "stat.txt").read_text(encoding="utf-8") == capture.stat
    assert (snapshot_dir / "commits.txt").read_text(encoding="utf-8") == capture.commits
    (git_repo / "app.py").write_text("def value():\n    return 1\n", encoding="utf-8")
    (git_repo / "new.bin").unlink()

    bundle = store.context_bundle(context_ref)
    assert Path(bundle["paths"]["patch"]).read_text(encoding="utf-8") == capture.patch
    assert (
        Path(bundle["paths"]["untracked"]) / "new.bin"
    ).read_bytes() == b"\x00review\xff"
    assert Path(bundle["paths"]["status"]).read_text(encoding="utf-8") == capture.status
    assert Path(bundle["paths"]["stat"]).read_text(encoding="utf-8") == capture.stat
    assert (
        Path(bundle["paths"]["commits"]).read_text(encoding="utf-8") == capture.commits
    )
    assert all(
        ".ledger/verdictledger" not in item.relative_path
        for item in capture.untracked_files
    )


@pytest.mark.parametrize(
    ("filename", "error"),
    [
        ("patch.diff", "worktree patch hash mismatch"),
        ("status.txt", "worktree status hash mismatch"),
        ("stat.txt", "worktree stat hash mismatch"),
        ("commits.txt", "worktree commits hash mismatch"),
    ],
)
def test_worktree_snapshot_hash_is_verified(
    git_repo: Path, filename: str, error: str
) -> None:
    initialize_project(git_repo)
    (git_repo / "app.py").write_text("def value():\n    return 3\n", encoding="utf-8")
    store = seed_active_baseline(git_repo)
    context_ref = store.create_context_from_capture(
        capture=capture_worktree(git_repo),
        request="Review local changes.",
        goal=generic_goal_contract(),
    )
    snapshot_ref = store.context(context_ref)["worktree_snapshot_ref"]
    snapshot_id = str(snapshot_ref).split(":", 1)[1]
    evidence_path = store.root / "snapshots" / snapshot_id / filename
    evidence_path.write_text("tampered", encoding="utf-8")

    with pytest.raises(VerdictLedgerStorageError, match=error):
        store.context_bundle(context_ref)


def test_external_reference_snapshot_is_hashed(git_repo: Path, tmp_path: Path) -> None:
    initialize_project(git_repo)
    store = seed_active_baseline(git_repo)
    external_reference = tmp_path / "policy.md"
    external_reference.write_bytes(b"External review policy.\n")
    context_ref = store.create_context_from_capture(
        capture=capture_worktree(git_repo),
        request="Review the external policy reference.",
        goal=generic_goal_contract(),
        reference_files=[external_reference],
    )
    descriptor = store.context(context_ref)["reference_descriptors"][0]
    assert descriptor["kind"] == "snapshot"
    snapshot_path = store.root / str(descriptor["snapshot_path"])
    assert snapshot_path.read_bytes() == external_reference.read_bytes()
    bundle = store.context_bundle(context_ref)
    materialized = Path(bundle["paths"]["references"][0]).read_bytes()
    assert materialized == external_reference.read_bytes()

    snapshot_path.write_bytes(b"tampered")
    with pytest.raises(
        VerdictLedgerStorageError, match="reference snapshot hash mismatch"
    ):
        store.context_bundle(context_ref)


def test_review_revisions_are_append_only(git_repo: Path) -> None:
    initialize_project(git_repo)
    paths = load_project_paths(git_repo)
    capture = capture_worktree(git_repo, exclude_paths=(paths.data_path,))
    store = seed_active_baseline(git_repo)
    context1 = store.create_context_from_capture(
        capture=capture,
        request="Can this be accepted?",
        goal=generic_goal_contract(),
        reference_files=[git_repo / "plan.md"],
    )
    review_ref, version1, path1 = store.create_review(
        context_ref=context1,
        verdict="request-changes",
        body="## Decision\n\nA regression test is missing.",
    )
    first_context = store.context(context1)
    context2 = store.create_context(
        target=GitTarget(**first_context["target"]),
        request="Check only whether the implementation matches the first plan item.",
        goal=generic_goal_contract(),
        reference_files=[git_repo / "plan.md"],
        repository_root=git_repo,
        worktree_snapshot_ref=first_context["worktree_snapshot_ref"],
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
    metadata1, body1, _ = store.review_version(review_ref, version1)
    metadata2, body2, _ = store.review_version(review_ref, version2)
    assert metadata1["schema_version"] == 4
    assert metadata2["schema_version"] == 4
    assert metadata1["baseline_ref"] == store.context(context1)["baseline_ref"]
    assert metadata2["baseline_ref"] == store.context(context2)["baseline_ref"]
    assert metadata1["goal"]["source"] == "generic"
    assert metadata1["review_focus"] == "Can this be accepted?"
    assert (
        metadata1["baseline_sha256"]
        == store.baseline(str(metadata1["baseline_ref"]))["body_sha256"]
    )
    assert metadata1["supersedes"] is None
    assert metadata2["supersedes"] == f"{review_ref}@v1"
    assert body1 == "## Decision\n\nA regression test is missing.\n"
    assert body2 == (
        "## Decision\n\nThe implementation item is satisfied; "
        "tests remain out of scope.\n"
    )
    assert "## Verdict" not in body1 and "## Verdict" not in body2
    assert path1.read_text(encoding="utf-8") != path2.read_text(encoding="utf-8")
    assert not (path1.parent / "index.json").exists()
    record = store.list_reviews()[0]
    assert record["latest_version"] == 2
    assert record["versions"] == [1, 2]


def test_revision_capture_accepts_explicit_pr_base(git_repo: Path) -> None:
    base = git(git_repo, "rev-parse", "HEAD")
    (git_repo / "app.py").write_text("def value():\n    return 2\n", encoding="utf-8")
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


def test_initialize_preserves_other_ledger_registrations(git_repo: Path) -> None:
    manifest_path = git_repo / ".ledger" / "ledger.toml"
    manifest = LedgerProjectManifest(
        schema_version=3,
        project_uuid=str(uuid.uuid4()),
        project_name="project",
        ledgers={
            "other": LedgerRegistration(
                name="other",
                mounts={"data": MountDefinition(name="data", storage="project")},
            )
        },
    )
    write_ledger_manifest(manifest_path, manifest)

    initialize_project(git_repo)

    loaded = load_ledger_project(git_repo)
    assert set(loaded.manifest.ledgers) == {"other", "verdictledger"}


@pytest.mark.parametrize("storage", ["project", "user-data"])
def test_initialize_supports_explicit_data_storage(
    git_repo: Path, storage: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "user-data"))
    paths = initialize_project(git_repo, data_storage=cast(StorageKind, storage))

    loaded = load_ledger_project(git_repo)
    assert loaded.effective_ledgers["verdictledger"].mounts["data"].storage == storage
    assert paths.data_path.is_dir()
    if storage == "project":
        assert paths.data_path == git_repo / ".ledger" / "verdictledger" / "data"
    else:
        assert git_repo not in paths.data_path.parents


def test_initialize_local_storage_override_keeps_shared_external_default(
    git_repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "user-data"))
    paths = initialize_project(
        git_repo,
        data_storage="user-data",
        local_storage_override=True,
    )

    loaded = load_ledger_project(git_repo)
    assert loaded.manifest.ledgers["verdictledger"].mounts["data"].storage == "external"
    assert (
        loaded.effective_ledgers["verdictledger"].mounts["data"].storage == "user-data"
    )
    assert (git_repo / ".ledger" / "ledger.local.toml").is_file()
    assert paths.data_path.is_dir()
    assert git_repo not in paths.data_path.parents


def test_artifact_store_does_not_create_store_marker(tmp_path: Path) -> None:
    root = tmp_path / "data"

    ArtifactStore(root)

    assert root.is_dir()
    assert not (root / "store.json").exists()


def test_artifact_store_does_not_create_inputs_area(tmp_path: Path) -> None:
    root = tmp_path / "data"

    ArtifactStore(root)

    assert not (root / "store.json").exists()
    assert not (root / "inputs").exists()


@pytest.mark.parametrize("binding_location", ["config", "data"])
def test_load_rejects_foreign_storage_binding(
    git_repo: Path, binding_location: str
) -> None:
    paths = initialize_project(git_repo)
    binding_root = (
        paths.config_root if binding_location == "config" else paths.data_path
    )
    binding_path = binding_root / ".ledger-project.toml"
    binding = binding_path.read_text(encoding="utf-8")
    binding_path.write_text(
        binding.replace(paths.project_uuid, str(uuid.uuid4())), encoding="utf-8"
    )

    with pytest.raises(
        VerdictLedgerConfigError, match="storage binding validation failed"
    ):
        load_project_paths(git_repo)


def test_initialize_preserves_existing_review_data(git_repo: Path) -> None:
    initialize_project(git_repo)
    store = seed_active_baseline(git_repo)
    paths = load_project_paths(git_repo)
    baseline_ref = store.active_baseline_ref()
    assert baseline_ref is not None
    assert not (paths.data_path / "store.json").exists()

    initialize_project(git_repo)

    reopened = ArtifactStore(paths.data_path, cache_root=paths.cache_path)
    assert reopened.active_baseline_ref() == baseline_ref
    assert reopened.baseline(baseline_ref)["ref"] == baseline_ref
    assert not (paths.data_path / "store.json").exists()


@pytest.mark.parametrize("edit_state", ["unstaged", "staged", "staged-plus-unstaged"])
def test_worktree_reference_snapshots_current_tracked_bytes(
    git_repo: Path, edit_state: str
) -> None:
    initialize_project(git_repo)
    store = seed_active_baseline(git_repo)
    reference = git_repo / "plan.md"
    reference.write_bytes(b"staged policy bytes\n")
    if edit_state in {"staged", "staged-plus-unstaged"}:
        git(git_repo, "add", "plan.md")
    if edit_state == "staged-plus-unstaged":
        reference.write_bytes(b"latest unstaged policy bytes\n")
    expected = reference.read_bytes()

    context_ref = store.create_context_from_capture(
        capture=capture_worktree(git_repo),
        request="Use the current worktree reference.",
        goal=generic_goal_contract(),
        reference_files=[reference],
    )
    descriptor = store.context(context_ref)["reference_descriptors"][0]

    assert descriptor["kind"] == "snapshot"
    snapshot_path = store.root / str(descriptor["snapshot_path"])
    assert snapshot_path.read_bytes() == expected


def test_unchanged_worktree_reference_keeps_git_blob_provenance(
    git_repo: Path,
) -> None:
    initialize_project(git_repo)
    store = seed_active_baseline(git_repo)
    reference = git_repo / "plan.md"
    head = git(git_repo, "rev-parse", "HEAD")

    context_ref = store.create_context_from_capture(
        capture=capture_worktree(git_repo),
        request="Use the unchanged tracked reference.",
        goal=generic_goal_contract(),
        reference_files=[reference],
    )
    descriptor = store.context(context_ref)["reference_descriptors"][0]
    materialized = Path(store.context_bundle(context_ref)["paths"]["references"][0])

    assert descriptor["kind"] == "git-blob"
    assert descriptor["commit"] == head
    assert materialized.read_bytes() == reference.read_bytes()


def test_untracked_worktree_reference_is_snapshotted(git_repo: Path) -> None:
    initialize_project(git_repo)
    store = seed_active_baseline(git_repo)
    reference = git_repo / "new-policy.md"
    reference.write_bytes(b"untracked policy\n")

    context_ref = store.create_context_from_capture(
        capture=capture_worktree(git_repo),
        request="Use the untracked reference.",
        goal=generic_goal_contract(),
        reference_files=[reference],
    )
    descriptor = store.context(context_ref)["reference_descriptors"][0]

    assert descriptor["kind"] == "snapshot"
    snapshot_path = store.root / str(descriptor["snapshot_path"])
    assert snapshot_path.read_bytes() == reference.read_bytes()


def test_generated_review_handouts_are_excluded_precisely(git_repo: Path) -> None:
    initialize_project(git_repo)
    store = seed_active_baseline(git_repo)
    generated = git_repo / "review-0001-v0001.md"
    unrelated = git_repo / "review-notes.md"
    nested = git_repo / "nested" / generated.name
    generated.write_text("generated handout", encoding="utf-8")
    unrelated.write_text("user review notes", encoding="utf-8")
    nested.parent.mkdir()
    nested.write_text("user nested document", encoding="utf-8")

    capture = capture_worktree(git_repo, exclude_paths=(store.root,))
    captured_paths = {item.relative_path for item in capture.untracked_files}

    assert "review-0001-v0001.md" not in captured_paths
    assert "?? review-0001-v0001.md" not in capture.status
    assert "review-notes.md" in captured_paths
    assert "nested/review-0001-v0001.md" in captured_paths
