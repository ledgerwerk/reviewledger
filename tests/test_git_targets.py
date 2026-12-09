from __future__ import annotations

import json
from pathlib import Path

import pytest

from verdictledger.cli import main
from verdictledger.errors import VerdictLedgerGitError
from verdictledger.git import (
    capture_branch,
    capture_range,
    capture_revision,
    capture_worktree,
)

from .conftest import git, seed_active_baseline


def _commit(repo: Path, relative_path: str, content: str, message: str) -> str:
    (repo / relative_path).write_text(content, encoding="utf-8")
    git(repo, "add", relative_path)
    git(repo, "commit", "-m", message)
    return git(repo, "rev-parse", "HEAD")


def test_revision_capture_preserves_selector_and_resolved_commit(
    git_repo: Path,
) -> None:
    initial = git(git_repo, "rev-parse", "HEAD")
    commit = _commit(git_repo, "app.py", "def value():\n    return 2\n", "change app")
    selector = commit[:10]

    capture = capture_revision(git_repo, selector)

    assert capture.kind == "revision"
    assert capture.target == selector
    assert capture.head == commit
    assert capture.head_ref == selector
    assert capture.base == initial
    assert capture.base_ref == initial


def test_two_dot_range_uses_its_explicit_endpoints(git_repo: Path) -> None:
    base = git(git_repo, "rev-parse", "HEAD")
    _commit(git_repo, "app.py", "def value():\n    return 2\n", "change app")
    head = _commit(
        git_repo,
        "plan.md",
        "# Plan\n\n- Review all changes.\n",
        "update plan",
    )
    expression = f"{base}..HEAD"

    capture = capture_range(git_repo, expression)

    assert capture.kind == "range"
    assert capture.target == expression
    assert capture.base_ref == base
    assert capture.head_ref == "HEAD"
    assert capture.base == base
    assert capture.head == head
    assert capture.merge_base is None
    assert "return 2" in capture.patch
    assert "Review all changes" in capture.patch


def test_three_dot_range_uses_merge_base_and_excludes_base_only_changes(
    git_repo: Path,
) -> None:
    initial = git(git_repo, "rev-parse", "HEAD")
    base_branch = git(git_repo, "symbolic-ref", "--short", "HEAD")
    git(git_repo, "checkout", "-b", "feature")
    feature_head = _commit(
        git_repo, "app.py", "def value():\n    return 2\n", "feature change"
    )
    git(git_repo, "checkout", base_branch)
    _commit(git_repo, "plan.md", "# Plan\n\n- Base-only change.\n", "base change")
    expression = f"{base_branch}...feature"

    capture = capture_range(git_repo, expression)

    assert capture.target == expression
    assert capture.base_ref == base_branch
    assert capture.head_ref == "feature"
    assert capture.base == initial
    assert capture.head == feature_head
    assert capture.merge_base == initial
    assert "return 2" in capture.patch
    assert "Base-only change" not in capture.patch


def test_branch_capture_uses_explicit_base_merge_base(git_repo: Path) -> None:
    initial = git(git_repo, "rev-parse", "HEAD")
    base_branch = git(git_repo, "symbolic-ref", "--short", "HEAD")
    git(git_repo, "checkout", "-b", "feature")
    feature_head = _commit(
        git_repo, "app.py", "def value():\n    return 3\n", "feature change"
    )

    capture = capture_branch(git_repo, "feature", base_revision=base_branch)

    assert capture.kind == "branch"
    assert capture.target == "feature"
    assert capture.base_ref == base_branch
    assert capture.head_ref == "feature"
    assert capture.base == initial
    assert capture.head == feature_head
    assert capture.merge_base == initial
    assert "return 3" in capture.patch


@pytest.mark.parametrize(
    "expression",
    ["", "..HEAD", "HEAD..", "HEAD....HEAD", "HEAD...HEAD..HEAD"],
)
def test_range_capture_rejects_malformed_expressions(
    git_repo: Path, expression: str
) -> None:
    with pytest.raises(VerdictLedgerGitError, match="malformed Git range"):
        capture_range(git_repo, expression)


def test_worktree_capture_records_the_exact_head(git_repo: Path) -> None:
    head = git(git_repo, "rev-parse", "HEAD")
    (git_repo / "app.py").write_text("def value():\n    return 4\n", encoding="utf-8")

    (git_repo / "review-10000-v10000.md").write_text(
        "# Generated review handout\\n", encoding="utf-8"
    )
    (git_repo / "review-10000-notes-v10000.md").write_text(
        "# Unrelated Markdown document\n", encoding="utf-8"
    )
    capture = capture_worktree(git_repo)

    assert capture.target == "WORKTREE"
    assert capture.base == head
    assert capture.head == head
    assert capture.captured_head == head
    assert [file.relative_path for file in capture.untracked_files] == [
        "review-10000-notes-v10000.md"
    ]
    assert "review-10000-v10000.md" not in capture.status
    assert "review-10000-notes-v10000.md" in capture.status


def test_context_cli_captures_ranges_and_branches(git_repo: Path, capsys) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    seed_active_baseline(git_repo)
    initial = git(git_repo, "rev-parse", "HEAD")
    main_head = _commit(
        git_repo, "app.py", "def value():\n    return 2\n", "main change"
    )
    first_main_commit = main_head
    main_head = _commit(
        git_repo,
        "plan.md",
        "# Plan\n\n- Main-only change.\n",
        "main policy",
    )

    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--range",
                f"{initial}..HEAD",
                "--request",
                "Review the explicit commit range.",
                "--generic",
                "--json",
            ]
        )
        == 0
    )
    range_context = json.loads(capsys.readouterr().out)
    assert range_context["target"]["kind"] == "range"
    assert range_context["target_base_revision"] == initial
    assert "untracked" not in range_context["paths"]
    range_metadata = json.loads(
        Path(range_context["paths"]["context"]).read_text(encoding="utf-8")
    )
    assert range_metadata["schema_version"] == 5
    range_target = range_metadata["target"]
    assert range_target["selector"] == f"{initial}..HEAD"
    assert range_target["base"] == initial
    assert range_target["head"] == main_head
    range_stat = Path(range_context["paths"]["stat"]).read_text(encoding="utf-8")
    range_commits = Path(range_context["paths"]["commits"]).read_text(encoding="utf-8")
    assert "app.py" in range_stat
    assert "plan.md" in range_stat
    assert first_main_commit in range_commits
    assert main_head in range_commits
    assert len(range_commits.splitlines()) == 2
    range_patch = Path(range_context["paths"]["patch"]).read_text(encoding="utf-8")
    base_ref = git(git_repo, "symbolic-ref", "--short", "HEAD")
    git(git_repo, "checkout", "-b", "feature")
    feature_head = _commit(
        git_repo,
        "plan.md",
        "# Plan\n\n- Branch-only change.\n",
        "feature change",
    )
    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--branch",
                "feature",
                "--base",
                base_ref,
                "--request",
                "Review the feature branch.",
                "--generic",
                "--json",
            ]
        )
        == 0
    )
    branch_context = json.loads(capsys.readouterr().out)
    assert branch_context["target"]["kind"] == "branch"
    assert branch_context["target"]["selector"] == "feature"
    assert branch_context["target"]["base_ref"] == base_ref
    assert branch_context["target_base_revision"] == main_head
    branch_metadata = json.loads(
        Path(branch_context["paths"]["context"]).read_text(encoding="utf-8")
    )
    assert branch_metadata["schema_version"] == 5
    branch_target = branch_metadata["target"]
    assert branch_target["selector"] == "feature"
    assert branch_target["base_ref"] == base_ref
    assert branch_target["head_ref"] == "feature"
    assert branch_target["base"] == main_head
    assert branch_target["head"] == feature_head
    assert branch_target["merge_base"] == main_head
    branch_stat = Path(branch_context["paths"]["stat"]).read_text(encoding="utf-8")
    branch_commits = Path(branch_context["paths"]["commits"]).read_text(
        encoding="utf-8"
    )
    assert "plan.md" in branch_stat
    assert feature_head in branch_commits
    assert len(branch_commits.splitlines()) == 1

    assert (
        main(
            [
                "context",
                "show",
                range_context["context_ref"],
                "--repo",
                str(git_repo),
                "--json",
            ]
        )
        == 0
    )
    refreshed_range = json.loads(capsys.readouterr().out)
    assert refreshed_range["target"]["head"] == main_head
    assert (
        Path(refreshed_range["paths"]["patch"]).read_text(encoding="utf-8")
        == range_patch
    )


def test_root_revision_has_stat_and_commit_evidence(git_repo: Path) -> None:
    head = git(git_repo, "rev-parse", "HEAD")

    capture = capture_revision(git_repo, head)

    assert capture.base is None
    assert "app.py" in capture.stat
    assert "plan.md" in capture.stat
    assert len(capture.commits.splitlines()) == 1
