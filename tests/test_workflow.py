from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from ledgercore import (
    load_ledger_project,
    set_local_mount_override,
    write_ledger_local_config,
    write_ledger_manifest,
)
from ledgercore.manifest import (
    LedgerProjectManifest,
    LedgerRegistration,
    MountDefinition,
)

from reviewledger.errors import (
    ReviewLedgerConfigError,
    ReviewLedgerStorageError,
)
from reviewledger.git import capture_revision, capture_worktree
from reviewledger.project import initialize_project, load_project_paths
from reviewledger.storage import ArtifactStore

from .conftest import git, seed_active_baseline


def test_initialize_registers_schema3_storage(git_repo: Path) -> None:
    paths = initialize_project(git_repo)

    assert paths.manifest_path.is_file()
    assert paths.config_path.is_file()
    assert (paths.data_path / ".ledger-project.toml").is_file()
    assert paths.config_root == git_repo / ".ledger" / "reviewledger"
    assert not (git_repo / ".reviewledger").exists()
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

    store = seed_active_baseline(git_repo)
    context_ref = store.create_context_from_capture(
        capture=capture_revision(git_repo, revision),
        request="Do the changes fulfill plan.md?",
        reference_files=[git_repo / "plan.md"],
    )
    bundle = store.context_bundle(context_ref)

    assert bundle["context"]["target"]["selector"] == revision
    assert Path(bundle["paths"]["request"]).read_text(encoding="utf-8") == (
        "Do the changes fulfill plan.md?"
    )
    assert "Change value to 2" in Path(bundle["paths"]["references"][0]).read_text(
        encoding="utf-8"
    )
    assert "return 2" in Path(bundle["paths"]["patch"]).read_text(encoding="utf-8")


def test_context_creation_requires_a_baseline_before_storing_capture(
    git_repo: Path,
) -> None:
    initialize_project(git_repo)
    paths = load_project_paths(git_repo)
    store = ArtifactStore(paths.data_path)
    capture = capture_worktree(git_repo, exclude_paths=(paths.data_path,))

    with pytest.raises(ReviewLedgerStorageError, match="no active baseline"):
        store.create_context_from_capture(
            capture=capture,
            request="Review without a learned baseline.",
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
        body=first_path.read_text(encoding="utf-8") + "\n<!-- revised -->\n",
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
    )
    explicit_context = store.create_context_from_capture(
        capture=capture,
        request="Use a specifically selected baseline.",
        baseline_ref=second_ref,
    )
    store.activate_baseline(second_ref)

    pinned = store.context_bundle(default_context)
    explicitly_pinned = store.context_bundle(explicit_context)
    assert pinned["context"]["schema_version"] == 2
    assert pinned["baseline_ref"] == first_ref
    assert pinned["paths"]["baseline"] == str(first_path)
    assert explicitly_pinned["baseline_ref"] == second_ref
    assert store.active_baseline_ref() == second_ref


def test_worktree_capture_includes_untracked_file_bytes(git_repo: Path) -> None:
    initialize_project(git_repo)
    (git_repo / "app.py").write_text("def value():\n    return 3\n", encoding="utf-8")
    (git_repo / "new.bin").write_bytes(b"\x00review\xff")

    store = seed_active_baseline(git_repo)
    paths = load_project_paths(git_repo)
    capture = capture_worktree(git_repo)
    context_ref = store.create_context_from_capture(
        capture=capture,
        request="Review local changes.",
    )
    context = store.context(context_ref)
    change_id = str(context["change_ref"]).split(":", 1)[1]
    change_dir = paths.data_path / "changes" / change_id

    assert "app.py" in capture.status
    assert ".ledger/reviewledger" not in capture.status
    assert any(item.relative_path == "new.bin" for item in capture.untracked_files)
    assert (change_dir / "untracked" / "new.bin").read_bytes() == b"\x00review\xff"
    bundle = store.context_bundle(context_ref)
    assert Path(bundle["paths"]["stat"]).read_text(encoding="utf-8") == capture.stat
    assert (
        Path(bundle["paths"]["untracked"]) / "new.bin"
    ).read_bytes() == b"\x00review\xff"
    assert "app.py" in capture.stat
    assert Path(bundle["paths"]["commits"]).read_text(encoding="utf-8") == ""
    assert all(
        ".ledger/reviewledger" not in item.relative_path
        for item in capture.untracked_files
    )
    assert "stat" in bundle["paths"]
    assert "commits" in bundle["paths"]


def test_review_revisions_are_append_only(git_repo: Path) -> None:
    initialize_project(git_repo)
    paths = load_project_paths(git_repo)
    capture = capture_worktree(git_repo, exclude_paths=(paths.data_path,))
    store = seed_active_baseline(git_repo)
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
    metadata1, body1, _ = store.review_version(review_ref, version1)
    metadata2, body2, _ = store.review_version(review_ref, version2)
    assert metadata1["schema_version"] == 2
    assert metadata2["schema_version"] == 2
    assert metadata1["baseline_ref"] == store.context(context1)["baseline_ref"]
    assert metadata2["baseline_ref"] == store.context(context2)["baseline_ref"]
    assert metadata1["supersedes"] is None
    assert metadata2["supersedes"] == f"{review_ref}@v1"
    assert body1 == "## Decision\n\nA regression test is missing.\n"
    assert body2 == (
        "## Decision\n\nThe implementation item is satisfied; "
        "tests remain out of scope.\n"
    )
    assert "## Verdict" not in body1 and "## Verdict" not in body2
    assert path1.read_text(encoding="utf-8") != path2.read_text(encoding="utf-8")
    index = json.loads((path1.parent / "index.json").read_text(encoding="utf-8"))
    assert index["schema_version"] == 2
    assert index["latest_version"] == 2
    assert len(index["versions"]) == 2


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
    assert set(loaded.manifest.ledgers) == {"other", "reviewledger"}


def test_init_rejects_non_project_registration(git_repo: Path) -> None:
    manifest = LedgerProjectManifest(
        schema_version=3,
        project_uuid=str(uuid.uuid4()),
        project_name="project",
        ledgers={
            "reviewledger": LedgerRegistration(
                name="reviewledger",
                mounts={"data": MountDefinition(name="data", storage="user-data")},
            )
        },
    )
    write_ledger_manifest(git_repo / ".ledger" / "ledger.toml", manifest)

    with pytest.raises(ReviewLedgerConfigError, match="must use project storage"):
        initialize_project(git_repo)


def test_load_rejects_non_project_local_override(git_repo: Path) -> None:
    initialize_project(git_repo)
    loaded = load_ledger_project(git_repo)
    overrides = set_local_mount_override(
        loaded,
        "reviewledger",
        "data",
        storage="external",
        root="../reviewledger-data",
    )
    write_ledger_local_config(loaded.locator.local_config_path, overrides)

    with pytest.raises(
        ReviewLedgerConfigError, match="local overrides are unsupported"
    ):
        load_project_paths(git_repo)


def test_artifact_store_writes_and_validates_schema2_marker(tmp_path: Path) -> None:
    root = tmp_path / "data"

    ArtifactStore(root)
    marker = json.loads((root / "store.json").read_text(encoding="utf-8"))

    assert marker == {"schema_version": 2, "tool": "reviewledger"}
    ArtifactStore(root)


def test_artifact_store_rejects_unmarked_records(tmp_path: Path) -> None:
    root = tmp_path / "data"
    old_record = root / "inputs" / "input-0001"
    old_record.mkdir(parents=True)
    (old_record / "metadata.json").write_text("{}", encoding="utf-8")

    with pytest.raises(ReviewLedgerStorageError, match="no migration is available"):
        ArtifactStore(root)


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
        ReviewLedgerConfigError, match="storage binding validation failed"
    ):
        load_project_paths(git_repo)


def test_initialize_preserves_existing_review_data(git_repo: Path) -> None:
    paths = initialize_project(git_repo)
    store = ArtifactStore(paths.data_path)
    input_ref = store.ingest_text(role="test", text="preserve me")
    marker_bytes = (paths.data_path / "store.json").read_bytes()

    initialize_project(git_repo)

    reopened = ArtifactStore(load_project_paths(git_repo).data_path)
    assert reopened.input_content_path(input_ref).read_text(encoding="utf-8") == (
        "preserve me"
    )
    assert (paths.data_path / "store.json").read_bytes() == marker_bytes
