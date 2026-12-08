from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from reviewledger.baseline import (
    BASELINE_SECTIONS,
    baseline_template,
    validate_baseline,
)
from reviewledger.cli import main
from reviewledger.git import repository_head
from reviewledger.project import initialize_project
from reviewledger.storage import ArtifactStore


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
    request_ref = str(first_metadata["request_ref"])
    source_ref = str(first_metadata["source_refs"][0])
    source_metadata = store.input_metadata(source_ref)

    assert first_metadata["repository_head"] == head
    assert store.input_content_path(request_ref).read_text(encoding="utf-8") == (
        "Establish the baseline exactly."
    )
    assert store.input_content_path(source_ref).read_bytes() == source_bytes
    assert source_metadata["source"] == "REVIEW_GUIDELINE.md"
    assert source_metadata["sha256"] == hashlib.sha256(source_bytes).hexdigest()
    baseline_path = Path(store.baseline_bundle(first_ref)["path"])
    assert baseline_path.read_text(encoding="utf-8") == body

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

    first_metadata_bytes = (
        paths.data_path / "baselines" / "baseline-0001" / "metadata.json"
    ).read_bytes()
    first_body_bytes = (
        paths.data_path / "baselines" / "baseline-0001" / "baseline.md"
    ).read_bytes()
    old_records = json.loads(
        (paths.data_path / "baselines" / "index.json").read_text(encoding="utf-8")
    )["records"]
    index = store.activate_baseline(second_ref)

    assert index["active_ref"] == second_ref
    assert index["records"] == old_records
    assert (
        paths.data_path / "baselines" / "baseline-0001" / "metadata.json"
    ).read_bytes() == first_metadata_bytes
    assert (
        paths.data_path / "baselines" / "baseline-0001" / "baseline.md"
    ).read_bytes() == first_body_bytes


def test_baseline_cli_create_revise_show_list_and_activate(
    git_repo: Path, tmp_path: Path, capsys
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    source = git_repo / "REVIEW_GUIDELINE.md"
    source.write_bytes(b"Project-specific policy.\n")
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
    assert Path(first["path"]).read_text(encoding="utf-8") == baseline_template()
    assert first["sources"][0].endswith("/REVIEW_GUIDELINE.md")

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
