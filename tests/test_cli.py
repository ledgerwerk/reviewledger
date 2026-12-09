from __future__ import annotations

import json
from pathlib import Path

import pytest

import reviewledger.cli as cli_module
from reviewledger.cli import build_parser, main
from reviewledger.models import GoalContract

from .conftest import git, seed_active_baseline


def test_cli_context_and_review(git_repo: Path, capsys) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    store = seed_active_baseline(git_repo)
    baseline_ref = store.active_baseline_ref()
    assert baseline_ref is not None

    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--worktree",
                "--baseline",
                baseline_ref,
                "--request",
                "Review the changes against plan.md.",
                "--generic",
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
    record_path = Path(review_result["record_path"])
    handout_path = Path(review_result["handout_path"])
    assert record_path.is_file()
    assert handout_path == git_repo / record_path.name
    assert handout_path.read_bytes() == record_path.read_bytes()
    assert "path" not in review_result
    assert review_result["baseline_ref"] == context_result["baseline_ref"]
    handout = Path(review_result["handout_path"]).read_text(encoding="utf-8")
    assert "## Decision" in handout
    assert "## Verdict" not in handout


def test_cli_revise_creates_second_document(
    git_repo: Path, capsys, tmp_path: Path
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    store = seed_active_baseline(git_repo)
    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--worktree",
                "--request",
                "Initial review.",
                "--goal",
                "Implement the pinned review goal.",
                "--json",
            ]
        )
        == 0
    )
    context_result = json.loads(capsys.readouterr().out)
    context = context_result["context_ref"]
    assert (
        main(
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
        )
        == 0
    )
    review = json.loads(capsys.readouterr().out)["review_ref"]
    body = tmp_path / "v2.md"
    body.write_text("## Decision\n\nNo blocking findings.\n", encoding="utf-8")

    assert (
        main(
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
        )
        == 0
    )
    result = json.loads(capsys.readouterr().out)
    assert (
        store.context(result["context_ref"])["goal"]["goal"]
        == "Implement the pinned review goal."
    )
    assert result["version"] == 2
    assert (
        Path(result["handout_path"]).read_bytes()
        == Path(result["record_path"]).read_bytes()
    )
    assert result["baseline_ref"] == context_result["baseline_ref"]
    assert Path(result["record_path"]).name.endswith("v0002.md")


def test_init_accepts_storage_options() -> None:
    args = build_parser().parse_args(
        [
            "init",
            "--data-storage",
            "project",
            "--external-root",
            "../reviewledger-data",
            "--local-storage-override",
        ]
    )

    assert args.data_storage == "project"
    assert args.external_root == "../reviewledger-data"
    assert args.local_storage_override is True


def test_cli_init_defaults_to_external_storage(git_repo: Path, capsys) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    result = json.loads(capsys.readouterr().out)

    assert Path(result["data_path"]).is_dir()
    assert Path(result["cache_path"]) != Path(result["data_path"])
    assert (git_repo / ".ledger" / "reviewledger" / ".ledger-project.toml").is_file()
    assert not (git_repo / ".ledger" / "reviewledger" / "data").exists()
    assert (git_repo.parent / "ledger" / ".ledger-store.toml").is_file()

    manifest = (git_repo / ".ledger" / "ledger.toml").read_text(encoding="utf-8")
    assert 'storage = "external"' in manifest
    assert 'root = "../ledger"' in manifest
    assert 'storage = "cache"' in manifest


def test_cli_revise_recaptures_targets_and_pins_review_baselines(
    git_repo: Path, capsys
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    store = seed_active_baseline(git_repo)
    baseline1 = store.active_baseline_ref()
    assert baseline1 is not None

    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--worktree",
                "--goal",
                "Original Taskledger-free goal.",
                "--request",
                "Initial review context.",
                "--json",
            ]
        )
        == 0
    )
    initial_context = json.loads(capsys.readouterr().out)
    assert (
        main(
            [
                "review",
                "create",
                "--repo",
                str(git_repo),
                "--context",
                initial_context["context_ref"],
                "--verdict",
                "request-changes",
                "--body",
                "## Decision\n\nReview the original target.",
                "--json",
            ]
        )
        == 0
    )
    initial_review = json.loads(capsys.readouterr().out)
    review_ref = initial_review["review_ref"]

    baseline1_body = Path(store.baseline_bundle(baseline1)["path"]).read_text(
        encoding="utf-8"
    )
    baseline2 = store.create_baseline(
        request="Add an accepted policy clarification.",
        source_files=[],
        body=baseline1_body + "\n<!-- approved clarification -->\n",
        repository_root=git_repo,
        repository_head=git(git_repo, "rev-parse", "HEAD"),
        supersedes=baseline1,
        activate=True,
    )
    initial_head = git(git_repo, "rev-parse", "HEAD")
    (git_repo / "app.py").write_text("def value():\n    return 2\n", encoding="utf-8")
    git(git_repo, "add", "app.py")
    git(git_repo, "commit", "-m", "main implementation change")
    main_head = git(git_repo, "rev-parse", "HEAD")

    assert (
        main(
            [
                "review",
                "revise",
                "--repo",
                str(git_repo),
                review_ref,
                "--range",
                f"{initial_head}..HEAD",
                "--request",
                "Review the entire new commit range.",
                "--verdict",
                "request-changes",
                "--body",
                "## Decision\n\nThe full range still needs correction.",
                "--json",
            ]
        )
        == 0
    )
    range_review = json.loads(capsys.readouterr().out)
    assert range_review["version"] == 2
    assert range_review["baseline_ref"] == baseline1

    assert (
        main(
            [
                "context",
                "show",
                "--repo",
                str(git_repo),
                range_review["context_ref"],
                "--json",
            ]
        )
        == 0
    )
    range_context = json.loads(capsys.readouterr().out)
    assert range_context["target"]["kind"] == "range"
    assert range_context["target"]["head"] == main_head
    assert range_context["goal"]["goal"] == "Original Taskledger-free goal."
    assert range_context["context"]["based_on_review"] == f"{review_ref}@v1"
    assert range_context["baseline_ref"] == baseline1

    base_ref = git(git_repo, "symbolic-ref", "--short", "HEAD")
    git(git_repo, "checkout", "-b", "feature")
    (git_repo / "plan.md").write_text(
        "# Plan\n\n- Feature-specific change.\n", encoding="utf-8"
    )
    git(git_repo, "add", "plan.md")
    git(git_repo, "commit", "-m", "feature change")
    feature_head = git(git_repo, "rev-parse", "HEAD")

    assert (
        main(
            [
                "review",
                "revise",
                "--repo",
                str(git_repo),
                review_ref,
                "--branch",
                "feature",
                "--base",
                base_ref,
                "--baseline",
                baseline2,
                "--goal",
                "Updated goal after revised requirements.",
                "--request",
                "Re-review the feature branch with the override baseline.",
                "--verdict",
                "accept",
                "--body",
                "## Decision\n\nThe branch is ready.",
                "--json",
            ]
        )
        == 0
    )
    branch_review = json.loads(capsys.readouterr().out)
    assert branch_review["version"] == 3
    assert branch_review["baseline_ref"] == baseline2
    assert branch_review["handout_path"].endswith("v0003.md")

    assert (
        main(
            [
                "context",
                "show",
                "--repo",
                str(git_repo),
                branch_review["context_ref"],
                "--json",
            ]
        )
        == 0
    )
    branch_context = json.loads(capsys.readouterr().out)
    assert branch_context["target"]["kind"] == "branch"
    assert branch_context["target"]["head"] == feature_head
    assert branch_context["context"]["based_on_review"] == f"{review_ref}@v2"
    assert branch_context["goal"]["goal"] == "Updated goal after revised requirements."
    assert branch_context["baseline_ref"] == baseline2

    assert (
        main(
            [
                "review",
                "show",
                "--repo",
                str(git_repo),
                review_ref,
                "--version",
                "3",
                "--json",
            ]
        )
        == 0
    )
    latest = json.loads(capsys.readouterr().out)
    assert latest["metadata"]["baseline_ref"] == baseline2
    assert latest["metadata"]["supersedes"] == f"{review_ref}@v2"
    assert "## Verdict" not in latest["body"]


def test_context_accepts_inline_goal_without_review_focus(
    git_repo: Path, capsys
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    seed_active_baseline(git_repo)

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
                "Implement the accepted storage redesign.",
                "--json",
            ]
        )
        == 0
    )
    context = json.loads(capsys.readouterr().out)

    assert context["goal"]["source"] == "inline"
    assert context["goal"]["goal"] == "Implement the accepted storage redesign."
    assert context["review_focus"] == ""


def test_cli_rejects_conflicting_goal_sources(git_repo: Path) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--revision",
                "HEAD",
                "--goal",
                "A goal.",
                "--generic",
            ]
        )

    assert exc_info.value.code == 2


def test_context_task_options_resolve_and_persist_task_goal(
    git_repo: Path, capsys, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    seed_active_baseline(git_repo)
    goal = GoalContract(
        source="taskledger",
        title="Accepted plan",
        goal="Implement the accepted plan.",
        criteria=(),
        todos=(),
        files=(),
        test_commands=(),
        expected_outputs=(),
        task_ref="task-0001",
        task_uuid="task-uuid-1",
        task_status="implementing",
        plan_id="plan-0002",
        plan_version=2,
        plan_hash="sha256:accepted-plan",
    )
    resolved: dict[str, object] = {}

    def fake_resolve_task_goal(
        _root: Path,
        task_ref: str,
        *,
        plan_version: int | None = None,
        use_latest_plan: bool = False,
    ) -> GoalContract:
        resolved.update(
            task_ref=task_ref,
            plan_version=plan_version,
            use_latest_plan=use_latest_plan,
        )
        return goal

    monkeypatch.setattr(cli_module, "resolve_task_goal", fake_resolve_task_goal)

    assert (
        main(
            [
                "context",
                "create",
                "--repo",
                str(git_repo),
                "--revision",
                "HEAD",
                "--task",
                "active",
                "--plan-version",
                "2",
                "--json",
            ]
        )
        == 0
    )
    context = json.loads(capsys.readouterr().out)

    assert resolved == {
        "task_ref": "active",
        "plan_version": 2,
        "use_latest_plan": False,
    }
    assert context["goal"]["source"] == "taskledger"
    assert context["goal"]["plan_hash"] == "sha256:accepted-plan"



def test_review_revise_reuses_or_clears_pinned_references(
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
            "Review the pinned implementation.",
            "--request",
            "Initial context.",
            "--ref",
            "plan.md",
            "--json",
        ]
    ) == 0
    initial_context = json.loads(capsys.readouterr().out)
    initial_descriptors = initial_context["reference_descriptors"]
    assert initial_descriptors

    assert main(
        [
            "review",
            "create",
            "--repo",
            str(git_repo),
            "--context",
            initial_context["context_ref"],
            "--verdict",
            "accept",
            "--body",
            "## Decision\n\nInitial review.",
            "--json",
        ]
    ) == 0
    review_ref = json.loads(capsys.readouterr().out)["review_ref"]
    (git_repo / "plan.md").write_text("Changed workspace policy.\n", encoding="utf-8")

    assert main(
        [
            "review",
            "revise",
            "--repo",
            str(git_repo),
            review_ref,
            "--verdict",
            "request-changes",
            "--body",
            "## Decision\n\nRe-review.",
            "--json",
        ]
    ) == 0
    reused = json.loads(capsys.readouterr().out)
    reused_context = store.context(reused["context_ref"])
    reused_reference = Path(
        store.context_bundle(reused["context_ref"])["paths"]["references"][0]
    )
    assert reused_context["reference_descriptors"] == initial_descriptors
    assert reused_reference.read_bytes() == (
        b"# Plan\n\n- Change value to 2.\n- Add a regression test.\n"
    )

    assert main(
        [
            "review",
            "revise",
            "--repo",
            str(git_repo),
            review_ref,
            "--verdict",
            "accept",
            "--body",
            "## Decision\n\nReferences intentionally cleared.",
            "--clear-ref",
            "--json",
        ]
    ) == 0
    cleared = json.loads(capsys.readouterr().out)
    assert store.context(cleared["context_ref"])["reference_descriptors"] == []



def test_context_create_requires_an_explicit_goal_source(
    git_repo: Path, capsys
) -> None:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    seed_active_baseline(git_repo)

    result = main(
        [
            "context",
            "create",
            "--repo",
            str(git_repo),
            "--worktree",
            "--request",
            "Review without selecting a goal mode.",
            "--json",
        ]
    )

    assert result == 2
    assert "choose one of --goal, --goal-file, or --generic" in capsys.readouterr().err



def _create_export_test_context(git_repo: Path, capsys) -> str:
    assert main(["init", "--repo", str(git_repo), "--json"]) == 0
    capsys.readouterr()
    seed_active_baseline(git_repo)
    assert main(
        [
            "context",
            "create",
            "--repo",
            str(git_repo),
            "--revision",
            "HEAD",
            "--generic",
            "--request",
            "Export test context.",
            "--json",
        ]
    ) == 0
    return json.loads(capsys.readouterr().out)["context_ref"]


def test_review_export_modes_and_existing_record_export(
    git_repo: Path, tmp_path: Path, capsys
) -> None:
    context_ref = _create_export_test_context(git_repo, capsys)
    seed_active_baseline(git_repo)
    assert main(
        [
            "review",
            "create",
            "--repo",
            str(git_repo),
            "--context",
            context_ref,
            "--verdict",
            "accept",
            "--body",
            "## Decision\n\nPersist without delivery.",
            "--no-export",
            "--json",
        ]
    ) == 0
    suppressed = json.loads(capsys.readouterr().out)
    record_path = Path(suppressed["record_path"])
    assert suppressed["handout_path"] is None
    assert record_path.is_file()
    assert not (git_repo / record_path.name).exists()

    output_dir = tmp_path / "handouts"
    output_dir.mkdir()
    assert main(
        [
            "review",
            "export",
            "--repo",
            str(git_repo),
            suppressed["review_ref"],
            "--version",
            "1",
            "--output",
            str(output_dir),
            "--json",
        ]
    ) == 0
    exported = json.loads(capsys.readouterr().out)
    handout_path = Path(exported["handout_path"])
    assert handout_path == output_dir / record_path.name
    assert handout_path.read_bytes() == record_path.read_bytes()

    assert main(
        [
            "review",
            "export",
            "--repo",
            str(git_repo),
            suppressed["review_ref"],
            "--version",
            "1",
            "--output",
            str(handout_path),
            "--json",
        ]
    ) == 0
    assert json.loads(capsys.readouterr().out)["handout_path"] == str(handout_path)

    custom_path = tmp_path / "custom-review-name.md"
    assert main(
        [
            "review",
            "create",
            "--repo",
            str(git_repo),
            "--context",
            context_ref,
            "--verdict",
            "request-changes",
            "--body",
            "## Decision\n\nCustom delivery path.",
            "--output",
            str(custom_path),
            "--json",
        ]
    ) == 0
    custom = json.loads(capsys.readouterr().out)
    assert custom["handout_path"] == str(custom_path)
    assert Path(custom["record_path"]).read_bytes() == custom_path.read_bytes()


def test_review_export_collision_keeps_record_retryable(
    git_repo: Path, tmp_path: Path, capsys
) -> None:
    context_ref = _create_export_test_context(git_repo, capsys)
    store = seed_active_baseline(git_repo)
    collision_path = git_repo / "review-0001-v0001.md"
    collision_path.write_text("unrelated existing document", encoding="utf-8")

    assert main(
        [
            "review",
            "create",
            "--repo",
            str(git_repo),
            "--context",
            context_ref,
            "--verdict",
            "accept",
            "--body",
            "## Decision\n\nCanonical result.",
            "--json",
        ]
    ) == 2
    error = capsys.readouterr().err
    record = store.list_reviews()[0]
    review_ref = str(record["ref"])
    _metadata, _body, record_path = store.review_version(review_ref)
    assert review_ref in error
    assert str(record_path) in error
    assert "review export" in error

    retry_path = tmp_path / "retry.md"
    assert main(
        [
            "review",
            "export",
            "--repo",
            str(git_repo),
            review_ref,
            "--output",
            str(retry_path),
            "--json",
        ]
    ) == 0
    assert retry_path.read_bytes() == record_path.read_bytes()



def test_review_compare_filters_provenance_metrics_and_mixed_context_rejection(
    git_repo: Path, tmp_path: Path, capsys
) -> None:
    context_ref = _create_export_test_context(git_repo, capsys)
    assessment_path = tmp_path / "assessment.json"
    assessment_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "criteria": [
                    {"id": "ac-0001", "assessment": "satisfied", "evidence": ["test"]}
                ],
                "findings": [
                    {
                        "id": "F-001",
                        "severity": "P1",
                        "title": "Missing check",
                        "location": "reviewledger/cli.py:10",
                        "scenario": "Invalid input reaches the command.",
                        "impact": "The command accepts an invalid review.",
                        "required_correction": "Reject invalid input.",
                        "validation": ["test_invalid_input"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def create_review(
        context: str,
        label: str,
        model: str,
        *,
        assessment: bool = False,
        efficiency: bool = False,
    ) -> dict[str, object]:
        command = [
            "review",
            "create",
            "--repo",
            str(git_repo),
            "--context",
            context,
            "--verdict",
            "request-changes",
            "--body",
            "## Decision\n\nReview result.",
            "--run-label",
            label,
            "--reviewer-model",
            model,
            "--reviewer-effort",
            "high",
            "--json",
        ]
        if assessment:
            command.extend(["--assessment-file", str(assessment_path)])
        if efficiency:
            command.extend(
                [
                    "--reviewer-duration-ms",
                    "1000",
                    "--reviewer-input-tokens",
                    "500",
                    "--reviewer-output-tokens",
                    "100",
                    "--reviewer-cost-usd",
                    "0.02",
                ]
            )
        assert main(command) == 0
        return json.loads(capsys.readouterr().out)

    first = create_review(
        context_ref, "run-a", "model-a", assessment=True, efficiency=True
    )
    create_review(context_ref, "run-b", "model-b")
    create_review(
        context_ref, "run-a-2", "model-a", assessment=True, efficiency=True
    )

    assert main(["review", "list", "--repo", str(git_repo)]) == 0
    human_list = capsys.readouterr().out
    assert "request-changes" in human_list
    assert "run-a model-a" in human_list

    assert main(
        [
            "review",
            "list",
            "--repo",
            str(git_repo),
            "--context",
            context_ref,
            "--model",
            "model-a",
            "--run-label",
            "run-a",
            "--json",
        ]
    ) == 0
    listed = json.loads(capsys.readouterr().out)
    assert len(listed) == 1
    assert listed[0]["review_ref"] == first["review_ref"]
    assert listed[0]["record_path"] == first["record_path"]
    assert listed[0]["handout_path"] == first["handout_path"]

    adjudication_path = tmp_path / "adjudication.json"
    adjudication_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "findings": [
                    {"id": "F-001", "severity": "P1", "status": "confirmed"},
                    {"id": "F-002", "severity": "P1", "status": "invalid"},
                ],
                "mandatory_criteria": ["ac-0001"],
                "expected_verdict": "request-changes",
            }
        ),
        encoding="utf-8",
    )
    report_path = tmp_path / "comparison.md"
    assert main(
        [
            "review",
            "compare",
            "--repo",
            str(git_repo),
            "--context",
            context_ref,
            "--adjudication-file",
            str(adjudication_path),
            "--output",
            str(report_path),
            "--json",
        ]
    ) == 0
    comparison = json.loads(capsys.readouterr().out)
    assert comparison["shared_context"] is True
    assert comparison["context"]["context_ref"] == context_ref
    assert comparison["context"]["baseline_sha256"]
    assert comparison["goal"]["source"] == "generic"
    metrics = next(
        review["metrics"]
        for review in comparison["reviews"]
        if review["reviewer"]["model"] == "model-a"
    )
    assert metrics == {
        "blocking_recall": 1.0,
        "blocking_false_positives": 0,
        "criterion_coverage": 1.0,
        "evidence_completeness": 1.0,
        "verdict_correct": True,
    }
    model_metrics = comparison["adjudication_metrics"]["model_metrics"]["model-a"]
    assert model_metrics["unique_true_positives"] == 1
    assert model_metrics["same_model_stability"] == 1.0
    assert model_metrics["efficiency"] == {
        "duration_ms": 1000.0,
        "input_tokens": 500.0,
        "output_tokens": 100.0,
        "cost_usd": 0.02,
    }
    report = report_path.read_text(encoding="utf-8")
    assert f"Shared context: `{context_ref}`" in report
    assert "Baseline:" in report
    assert "Task:" in report
    assert "Plan:" in report

    assert main(
        [
            "context",
            "create",
            "--repo",
            str(git_repo),
            "--revision",
            "HEAD",
            "--generic",
            "--request",
            "Another review context.",
            "--json",
        ]
    ) == 0
    other_context = json.loads(capsys.readouterr().out)["context_ref"]
    third = create_review(other_context, "run-c", "model-c")
    assert main(
        [
            "review",
            "compare",
            "--repo",
            str(git_repo),
            "--context",
            context_ref,
            "--review",
            str(first["review_ref"]),
            "--review",
            str(third["review_ref"]),
        ]
    ) == 2
    assert "cannot compare mixed contexts" in capsys.readouterr().err
