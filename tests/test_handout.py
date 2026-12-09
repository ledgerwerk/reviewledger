from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from reviewledger.assessments import parse_review_assessment
from reviewledger.cli import main
from reviewledger.errors import ReviewLedgerError, ReviewLedgerStorageError
from reviewledger.models import ReviewerMetadata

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
    assert context["goal"]["source"] == "generic"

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
    assert shown["metadata"]["goal"]["source"] == "generic"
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



def test_reviewer_metadata_and_assessment_sidecar_are_per_version(
    git_repo: Path, capsys
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    store = seed_active_baseline(git_repo)
    assert main(
        [
            "context",
            "create",
            "--repo",
            str(git_repo),
            "--revision",
            "HEAD",
            "--goal",
            "Check accepted criteria and finding evidence.",
            "--json",
        ]
    ) == 0
    context_ref = json.loads(capsys.readouterr().out)["context_ref"]
    reviewer = ReviewerMetadata(
        run_label="terra-low-01",
        provider="openai-codex",
        model="gpt-6.1-terra",
        reasoning_effort="low",
        harness="opencode",
        session_id="session-01",
        skill_sha256="sha256:skill",
        harness_version="1.2.3",
        duration_ms=91000,
        input_tokens=1200,
        output_tokens=300,
        cost_usd=0.25,
    )
    assessment = parse_review_assessment(
        {
            "schema_version": 1,
            "criteria": [
                {
                    "id": "ac-0001",
                    "assessment": "satisfied",
                    "evidence": ["reviewledger/storage.py"],
                }
            ],
            "todos": [
                {
                    "id": "todo-0001",
                    "claimed_status": "done",
                    "assessment": "unclear",
                    "evidence": ["check-0001"],
                }
            ],
            "findings": [
                {
                    "id": "F001",
                    "severity": "P1",
                    "title": "Persisted body hash mismatch",
                    "location": "reviewledger/storage.py",
                    "scenario": "Create a baseline without a final newline.",
                    "impact": "The baseline cannot be read back.",
                    "required_correction": "Hash canonical bytes.",
                    "validation": ["isolated regression test"],
                }
            ],
            "validation": [{"command": "pytest -q", "result": "passed"}],
        }
    )

    review_ref, version, record_path = store.create_review(
        context_ref=context_ref,
        verdict="request-changes",
        body="## Decision\\n\\nOne blocking defect.",
        reviewer=reviewer,
        assessment=assessment,
    )
    metadata, _body, _path = store.review_version(review_ref, version)
    sidecar_path = record_path.with_suffix(".json")
    sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))

    assert metadata["schema_version"] == 4
    assert metadata["reviewer"] == asdict(reviewer)
    assert sidecar["review_ref"] == review_ref
    assert sidecar["version"] == version
    assert sidecar["verdict"] == "request-changes"
    assert sidecar["context_ref"] == context_ref
    assert sidecar["findings"][0]["id"] == "F001"
    assert store.review_assessment(review_ref, version) == sidecar


    reviewer_v2 = ReviewerMetadata(run_label="sol-01", model="gpt-sol")
    review_ref_v2, version_v2, _record_path_v2 = store.create_review(
        context_ref=context_ref,
        verdict="accept",
        body="## Decision\\n\\nIndependent version metadata.",
        review_ref=review_ref,
        reviewer=reviewer_v2,
    )
    assert review_ref_v2 == review_ref
    assert version_v2 == 2
    metadata_v2, _body_v2, _path_v2 = store.review_version(review_ref, version_v2)
    assert metadata_v2["reviewer"] == asdict(reviewer_v2)
    assert store.review_version(review_ref, version)[0]["reviewer"] == asdict(reviewer)
    assert store.review_assessment(review_ref, version) == sidecar
    assert store.review_assessment(review_ref, version_v2) is None

    sidecar["context_ref"] = "rv:context-9999"
    sidecar_path.write_text(json.dumps(sidecar), encoding="utf-8")
    with pytest.raises(ReviewLedgerStorageError, match="identity does not match"):
        store.review_assessment(review_ref, version)


def test_review_assessment_rejects_invalid_values() -> None:
    with pytest.raises(ReviewLedgerError, match="unsupported value"):
        parse_review_assessment(
            {
                "schema_version": 1,
                "findings": [{"id": "F001", "severity": "P4"}],
            }
        )
