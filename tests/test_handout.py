from __future__ import annotations

import json
from pathlib import Path

from reviewledger.cli import main

from .conftest import seed_active_baseline

FIXTURES = Path(__file__).parent / "fixtures"


def test_goal_aware_handout_is_persisted_with_goal_provenance(
    git_repo: Path, capsys
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    seed_active_baseline(git_repo)
    body_path = FIXTURES / "goal-aware-review.md"

    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--revision",
                "HEAD",
                "--goal",
                "Implement the requested behavior.",
                "--json",
            ]
        )
        == 0
    )
    context = json.loads(capsys.readouterr().out)
    assert (
        main(
            [
                "review",
                "create",
                "--repo",
                str(git_repo),
                "--context",
                context["context_ref"],
                "--verdict",
                "accept",
                "--body-file",
                str(body_path),
                "--json",
            ]
        )
        == 0
    )
    created = json.loads(capsys.readouterr().out)

    assert (
        main(
            ["review", "show", "--repo", str(git_repo), created["review_ref"], "--json"]
        )
        == 0
    )
    shown = json.loads(capsys.readouterr().out)
    assert shown["body"] == body_path.read_text(encoding="utf-8")
    assert shown["metadata"]["goal"]["goal"] == "Implement the requested behavior."
    for heading in (
        "## Goal",
        "## Goal coverage",
        "## Tasklist verification",
        "## Independent general review",
    ):
        assert heading in shown["body"]


def test_generic_handout_states_that_requirement_fulfillment_was_not_evaluated(
    git_repo: Path, capsys
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    seed_active_baseline(git_repo)
    body_path = FIXTURES / "generic-review.md"

    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--revision",
                "HEAD",
                "--generic",
                "--json",
            ]
        )
        == 0
    )
    context = json.loads(capsys.readouterr().out)
    assert context["goal"]["source"] == "none"

    assert (
        main(
            [
                "review",
                "create",
                "--repo",
                str(git_repo),
                "--context",
                context["context_ref"],
                "--verdict",
                "accept",
                "--body-file",
                str(body_path),
                "--json",
            ]
        )
        == 0
    )
    created = json.loads(capsys.readouterr().out)
    assert (
        main(
            ["review", "show", "--repo", str(git_repo), created["review_ref"], "--json"]
        )
        == 0
    )
    shown = json.loads(capsys.readouterr().out)
    assert shown["metadata"]["goal"]["source"] == "none"
    assert (
        "No task/goal contract was supplied. This is a generic "
        "code-quality/correctness review; requirement fulfillment was not evaluated."
    ) in shown["body"]


def test_reviewledger_skill_requires_goal_coverage_and_generic_disclaimer() -> None:
    skill_path = Path(__file__).parents[1] / "skills" / "reviewledger" / "SKILL.md"
    skill = skill_path.read_text(encoding="utf-8")

    for required in (
        "## Goal coverage",
        "## Tasklist verification",
        "## Independent general review",
        (
            "No task/goal contract was supplied. This is a generic "
            "code-quality/correctness review; requirement fulfillment "
            "was not evaluated."
        ),
        "Do not treat Taskledger `done` as proof",
    ):
        assert required in skill
