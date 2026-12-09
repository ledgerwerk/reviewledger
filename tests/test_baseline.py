from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from ledgercore import read_front_matter_document

from verdictledger.baseline import (
    BASELINE_SECTIONS,
    baseline_template,
    validate_baseline,
)
from verdictledger.cli import main
from verdictledger.errors import VerdictLedgerStorageError
from verdictledger.git import capture_worktree, repository_head
from verdictledger.goals import generic_goal_contract
from verdictledger.project import initialize_project
from verdictledger.storage import ArtifactStore, _canonical_markdown_body

from .conftest import git


def test_baseline_template_has_required_sections_and_severities() -> None:
    body = baseline_template()

    assert all(heading in body for heading in BASELINE_SECTIONS)
    assert validate_baseline(body) == []


def test_baseline_validation_rejects_empty_markdown() -> None:
    assert validate_baseline(" \n") == ["baseline Markdown must not be empty"]


@pytest.mark.parametrize(
    "heading",
    [
        "## Severity calibration",
        "## Finding bar",
        "## Known pre-existing debt",
        "## Validation expectations",
    ],
)
def test_baseline_validation_rejects_missing_required_sections(heading: str) -> None:
    body = baseline_template().replace(f"{heading}\n", "## Removed section\n")

    errors = validate_baseline(body)

    assert any(f"missing required section: {heading}" == error for error in errors)
    if heading == "## Severity calibration":
        assert all(
            f"severity calibration must include {severity}" in errors
            for severity in ("P0", "P1", "P2", "P3")
        )


def test_baseline_cli_template_and_validate(tmp_path: Path, capsys) -> None:
    body_path = tmp_path / "baseline.md"

    assert main(["baseline", "template", "--output", str(body_path), "--json"]) == 0
    template_result = json.loads(capsys.readouterr().out)
    assert template_result["path"] == str(body_path.resolve())
    assert validate_baseline(body_path.read_text(encoding="utf-8")) == []

    assert main(["baseline", "validate", "--body-file", str(body_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"errors": [], "valid": True}

    body_path.write_text("# Incomplete baseline\n", encoding="utf-8")
    assert main(["baseline", "validate", "--body-file", str(body_path), "--json"]) == 1
    invalid_result = json.loads(capsys.readouterr().out)
    assert invalid_result["valid"] is False
    assert invalid_result["errors"]


def test_baseline_storage_is_append_only_and_tracks_sources(git_repo: Path) -> None:
    paths = initialize_project(git_repo)
    store = ArtifactStore(paths.data_path)
    source = git_repo / "REVIEW_GUIDELINE.md"
    source_bytes = b"# Rules\r\nKeep this exact.\r\n"
    source.write_bytes(source_bytes)
    git(git_repo, "add", "REVIEW_GUIDELINE.md")
    git(git_repo, "commit", "-m", "add review guideline")
    head = repository_head(git_repo)
    body = baseline_template()

    first_ref = store.create_baseline(
        request="Establish the baseline exactly.",
        source_files=[source],
        body=body,
        repository_root=git_repo,
        repository_head=head,
    )
    first_metadata = store.baseline(first_ref)
    descriptor = first_metadata["source_descriptors"][0]

    assert first_metadata["source_revision"] == head
    assert first_metadata["learning_request"] == "Establish the baseline exactly."
    assert descriptor["kind"] == "git-blob"
    assert descriptor["path"] == "REVIEW_GUIDELINE.md"
    assert descriptor["blob"] == git(
        git_repo, "rev-parse", f"{head}:REVIEW_GUIDELINE.md"
    )
    assert not (paths.data_path / "inputs").exists()
    baseline_path = Path(store.baseline_bundle(first_ref)["path"])

    _metadata, stored_body = read_front_matter_document(baseline_path)
    assert stored_body == body

    second_ref = store.create_baseline(
        request="Add the accepted incident evidence.",
        source_files=[],
        body=body + "\n<!-- revised -->\n",
        repository_root=git_repo,
        repository_head=head,
        supersedes=first_ref,
        activate=False,
    )
    second_metadata = store.baseline(second_ref)
    assert second_metadata["supersedes"] == first_ref
    assert store.active_baseline_ref() == first_ref
    assert len(store.list_baselines()) == 2

    first_document_bytes = baseline_path.read_bytes()
    activation = store.activate_baseline(second_ref)

    assert activation["active_ref"] == second_ref
    assert baseline_path.read_bytes() == first_document_bytes
    assert not (paths.data_path / "baselines" / "index.json").exists()
    assert not (paths.data_path / "baselines" / "baseline-0001").exists()
    assert (paths.data_path / "baselines" / "state.toml").is_file()


def test_baseline_cli_create_revise_show_list_and_activate(
    git_repo: Path, tmp_path: Path, capsys
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    source = git_repo / "REVIEW_GUIDELINE.md"
    source.write_bytes(b"Baseline policy at target base.\n")
    git(git_repo, "add", "REVIEW_GUIDELINE.md")
    git(git_repo, "commit", "-m", "add baseline policy")
    base_revision = git(git_repo, "rev-parse", "HEAD")
    source.write_bytes(b"Policy changed by the target.\n")
    git(git_repo, "add", "REVIEW_GUIDELINE.md")
    git(git_repo, "commit", "-m", "change policy with target")
    body_path = tmp_path / "baseline.md"
    body_path.write_text(baseline_template(), encoding="utf-8")

    assert (
        main(
            [
                "baseline",
                "create",
                "--repo",
                str(git_repo),
                "--request",
                "Learn this repository's review policy.",
                "--source-revision",
                base_revision,
                "--source",
                "REVIEW_GUIDELINE.md",
                "--body-file",
                str(body_path),
                "--json",
            ]
        )
        == 0
    )
    first = json.loads(capsys.readouterr().out)
    first_ref = first["baseline_ref"]
    assert first["active"] is True
    _metadata, stored_body = read_front_matter_document(Path(first["path"]))
    assert stored_body == baseline_template()
    assert first["source_revision"] == base_revision
    assert first["sources"][0]["kind"] == "git-blob"
    assert first["sources"][0]["path"] == "REVIEW_GUIDELINE.md"
    assert first["sources"][0]["commit"] == base_revision
    assert first["sources"][0]["blob"] == git(
        git_repo, "rev-parse", f"{base_revision}:REVIEW_GUIDELINE.md"
    )

    assert (
        main(
            [
                "baseline",
                "revise",
                first_ref,
                "--repo",
                str(git_repo),
                "--request",
                "Add accepted incident evidence.",
                "--source",
                "REVIEW_GUIDELINE.md",
                "--body-file",
                str(body_path),
                "--no-activate",
                "--json",
            ]
        )
        == 0
    )
    second = json.loads(capsys.readouterr().out)
    second_ref = second["baseline_ref"]
    assert second["active"] is False

    assert main(["baseline", "list", "--repo", str(git_repo), "--json"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing["active_ref"] == first_ref
    assert [record["ref"] for record in listing["records"]] == [first_ref, second_ref]

    assert (
        main(["baseline", "show", "--active", "--repo", str(git_repo), "--json"]) == 0
    )
    shown = json.loads(capsys.readouterr().out)
    assert shown["metadata"]["ref"] == first_ref
    assert Path(shown["path"]).is_file()

    assert (
        main(["baseline", "activate", second_ref, "--repo", str(git_repo), "--json"])
        == 0
    )
    activated = json.loads(capsys.readouterr().out)
    assert activated["active_ref"] == second_ref


def test_baseline_rejects_sources_added_after_policy_revision(git_repo: Path) -> None:
    paths = initialize_project(git_repo)
    source_revision = repository_head(git_repo)
    source = git_repo / "NEW_REVIEW_POLICY.md"
    source.write_text("Policy introduced by the target.\n", encoding="utf-8")
    git(git_repo, "add", "NEW_REVIEW_POLICY.md")
    git(git_repo, "commit", "-m", "add target policy")
    store = ArtifactStore(paths.data_path, cache_root=paths.cache_path)

    with pytest.raises(
        VerdictLedgerStorageError, match="unavailable at source revision"
    ):
        store.create_baseline(
            request="Learn only pre-existing policy.",
            source_files=[source],
            body=baseline_template(),
            repository_root=git_repo,
            repository_head=source_revision,
        )


@pytest.mark.parametrize("ending", ["single", "none", "multiple", "crlf", "cr"])
def test_baseline_hash_matches_canonical_persisted_body(
    git_repo: Path, ending: str
) -> None:
    paths = initialize_project(git_repo)
    store = ArtifactStore(paths.data_path)
    body = baseline_template()
    if ending == "none":
        body = body.rstrip("\n")
    elif ending == "multiple":
        body = body.rstrip("\n") + "\n\n\n"
    elif ending == "crlf":
        body = body.replace("\n", "\r\n")
    elif ending == "cr":
        body = body.replace("\n", "\r")

    reference = store.create_baseline(
        request="Normalize authored Markdown before hashing.",
        source_files=[],
        body=body,
        repository_root=git_repo,
        repository_head=repository_head(git_repo),
    )
    metadata = store.baseline(reference)
    path = Path(store.baseline_bundle(reference)["path"])
    _document_metadata, persisted_body = read_front_matter_document(path)
    expected_body = body.replace("\r\n", "\n").replace("\r", "\n")
    expected_body = expected_body.rstrip("\n") + "\n"

    assert persisted_body == expected_body
    assert (
        metadata["body_sha256"]
        == hashlib.sha256(persisted_body.encode("utf-8")).hexdigest()
    )
    assert _canonical_markdown_body("") == ""

    store.activate_baseline(reference)
    context_ref = store.create_context_from_capture(
        capture=capture_worktree(git_repo),
        request="Reuse the normalized baseline.",
        goal=generic_goal_contract(),
    )
    assert store.context(context_ref)["baseline_ref"] == reference
