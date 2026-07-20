from __future__ import annotations

import json
from pathlib import Path

from reviewledger.cli import main


def test_cli_context_and_review(git_repo: Path, capsys) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()

    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--worktree",
                "--request",
                "Review the changes against plan.md.",
                "--ref",
                "plan.md",
                "--json",
            ]
        )
        == 0
    )
    context_result = json.loads(capsys.readouterr().out)
    body = git_repo / "review-body.md"
    body.write_text(
        "## Decision\n\nThe clean worktree does not implement the plan.\n",
        encoding="utf-8",
    )

    assert (
        main(
            [
                "review",
                "create",
                "--repo",
                str(git_repo),
                "--context",
                context_result["context_ref"],
                "--verdict",
                "request-changes",
                "--body-file",
                str(body),
                "--json",
            ]
        )
        == 0
    )
    review_result = json.loads(capsys.readouterr().out)
    assert review_result["review_ref"] == "rv:review-0001"
    assert Path(review_result["path"]).is_file()


def test_cli_revise_creates_second_document(
    git_repo: Path, capsys, tmp_path: Path
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    assert main(
        [
            "context",
            "create",
            "--repo",
            str(git_repo),
            "--worktree",
            "--request",
            "Initial review.",
            "--json",
        ]
    ) == 0
    context = json.loads(capsys.readouterr().out)["context_ref"]
    assert main(
        [
            "review",
            "create",
            "--repo",
            str(git_repo),
            "--context",
            context,
            "--verdict",
            "needs-review",
            "--body",
            "## Decision\n\nMore evidence is required.",
            "--json",
        ]
    ) == 0
    review = json.loads(capsys.readouterr().out)["review_ref"]
    body = tmp_path / "v2.md"
    body.write_text("## Decision\n\nNo blocking findings.\n", encoding="utf-8")

    assert main(
        [
            "review",
            "revise",
            "--repo",
            str(git_repo),
            review,
            "--request",
            "Re-check only plan compliance.",
            "--verdict",
            "accept",
            "--body-file",
            str(body),
            "--json",
        ]
    ) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["version"] == 2
    assert Path(result["path"]).name.endswith("v0002.md")
