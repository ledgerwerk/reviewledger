"""Command-line interface for agent-driven review capture."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

from ledgercore import (
    AtomicWriteError,
    StorageKind,
    atomic_create_text,
    atomic_write_text,
)

from verdictledger import __version__
from verdictledger.assessments import parse_review_assessment
from verdictledger.baseline import baseline_template, validate_baseline
from verdictledger.errors import VerdictLedgerError
from verdictledger.git import (
    capture_branch,
    capture_range,
    capture_revision,
    capture_worktree,
    repository_head,
)
from verdictledger.goals import deserialize_goal_contract, resolve_goal_contract
from verdictledger.handout_names import is_review_handout_name
from verdictledger.models import (
    GitTarget,
    GoalContract,
    ReviewAssessment,
    ReviewerMetadata,
    Verdict,
)
from verdictledger.project import (
    DEFAULT_DATA_STORAGE,
    DEFAULT_EXTERNAL_ROOT,
    initialize_project,
    load_project_paths,
)
from verdictledger.storage import ArtifactStore
from verdictledger.taskledger_adapter import resolve_task_goal

VERDICTS = ("accept", "request-changes", "blocked", "needs-review")


def _store(repo: Path) -> tuple[ArtifactStore, Path]:
    paths = load_project_paths(repo)
    return (
        ArtifactStore(paths.data_path, cache_root=paths.cache_path),
        paths.project_root,
    )


def _request_text(args: argparse.Namespace) -> str:
    if args.request is not None:
        return str(args.request)
    if args.request_file is not None:
        try:
            return Path(args.request_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise VerdictLedgerError(
                f"unable to read request file {args.request_file}: {exc}"
            ) from exc
    return ""


def _body_text(args: argparse.Namespace) -> str:
    if args.body is not None:
        return str(args.body)
    if args.body_file is not None:
        try:
            return Path(args.body_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise VerdictLedgerError(
                f"unable to read body file {args.body_file}: {exc}"
            ) from exc
    raise VerdictLedgerError("a review body or body file is required")


def _reference_paths(values: Sequence[str], root: Path) -> list[Path]:
    paths: list[Path] = []
    for value in values:
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = candidate.resolve()
        if not candidate.is_file():
            raise VerdictLedgerError(f"reference file does not exist: {value}")
        paths.append(candidate)
    return paths


def _emit(data: MappingLike, *, json_output: bool, human: str) -> None:
    if json_output:
        print(
            json.dumps(
                data,
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    else:
        print(human)


def _export_handout(
    canonical_path: Path,
    *,
    project_root: Path,
    output: str | None,
) -> Path:
    if not is_review_handout_name(canonical_path.name):
        raise VerdictLedgerError(
            f"unexpected canonical review handout filename: {canonical_path.name}"
        )
    try:
        canonical_bytes = canonical_path.read_bytes()
    except OSError as exc:
        raise VerdictLedgerError(
            f"unable to read canonical review record {canonical_path}: {exc}"
        ) from exc

    if output is None:
        destination = project_root / canonical_path.name
    else:
        requested = Path(output)
        if not requested.is_absolute():
            requested = project_root / requested
        if requested.is_dir() or output.endswith("/"):
            destination = requested / canonical_path.name
        else:
            destination = requested
    destination = destination.resolve()

    if destination.exists():
        if destination.is_file() and destination.read_bytes() == canonical_bytes:
            return destination
        raise VerdictLedgerError(
            f"handout export collision: {destination} already exists with "
            "different content"
        )

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(canonical_bytes)
    except Exception as exc:
        if destination.is_file() and destination.read_bytes() == canonical_bytes:
            return destination
        raise VerdictLedgerError(
            f"unable to export handout to {destination}: {exc}"
        ) from exc
    return destination


def _export_persisted_handout(
    canonical_path: Path,
    *,
    project_root: Path,
    output: str | None,
    review_ref: str,
    version: int,
) -> Path | None:
    try:
        return _export_handout(
            canonical_path,
            project_root=project_root,
            output=output,
        )
    except VerdictLedgerError as exc:
        raise VerdictLedgerError(
            f"{exc}. Review {review_ref} v{version} was already persisted at "
            f"{canonical_path}; retry with `verdictledger review export {review_ref} "
            f"--version {version} --repo {project_root}`."
        ) from exc


def _reviewer_metadata(args: argparse.Namespace) -> ReviewerMetadata | None:
    values = (
        args.run_label,
        args.reviewer_provider,
        args.reviewer_model,
        args.reviewer_effort,
        args.reviewer_harness,
        args.reviewer_session_id,
        args.reviewer_skill_sha256,
        args.reviewer_harness_version,
        args.reviewer_duration_ms,
        args.reviewer_input_tokens,
        args.reviewer_output_tokens,
        args.reviewer_cost_usd,
    )
    numeric_values = {
        "--reviewer-duration-ms": args.reviewer_duration_ms,
        "--reviewer-input-tokens": args.reviewer_input_tokens,
        "--reviewer-output-tokens": args.reviewer_output_tokens,
        "--reviewer-cost-usd": args.reviewer_cost_usd,
    }
    for flag, value in numeric_values.items():
        if value is not None and value < 0:
            raise VerdictLedgerError(f"{flag} must be non-negative")
    if args.reviewer_cost_usd is not None and not math.isfinite(args.reviewer_cost_usd):
        raise VerdictLedgerError("--reviewer-cost-usd must be finite")
    if not any(value is not None for value in values):
        return None
    return ReviewerMetadata(
        run_label=args.run_label,
        provider=args.reviewer_provider,
        model=args.reviewer_model,
        reasoning_effort=args.reviewer_effort,
        harness=args.reviewer_harness,
        session_id=args.reviewer_session_id,
        skill_sha256=args.reviewer_skill_sha256,
        harness_version=args.reviewer_harness_version,
        duration_ms=args.reviewer_duration_ms,
        input_tokens=args.reviewer_input_tokens,
        output_tokens=args.reviewer_output_tokens,
        cost_usd=args.reviewer_cost_usd,
    )


def _assessment_file(args: argparse.Namespace) -> ReviewAssessment | None:
    if args.assessment_file is None:
        return None
    path = Path(args.assessment_file)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VerdictLedgerError(
            f"unable to read assessment file {path}: {exc}"
        ) from exc
    return parse_review_assessment(value)


def _known_handout_path(project_root: Path, record_path: Path) -> Path | None:
    candidate = project_root / record_path.name
    if candidate.is_file() and candidate.read_bytes() == record_path.read_bytes():
        return candidate
    return None


MappingLike = dict[str, Any]


def _context_create(args: argparse.Namespace) -> int:
    repo = Path(args.repo)
    store, root = _store(repo)
    request = _request_text(args)
    goal = _goal_contract_from_args(args, root)
    refs = _reference_paths(args.ref, root)
    if args.range is not None and args.base is not None:
        raise VerdictLedgerError("--base cannot be used with --range")
    if args.base is not None and args.revision is None and args.branch is None:
        raise VerdictLedgerError("--base requires --revision or --branch")
    if args.branch is not None and args.base is None:
        raise VerdictLedgerError("--branch requires --base")
    if args.revision is not None:
        capture = capture_revision(root, args.revision, base_revision=args.base)
    elif args.range is not None:
        capture = capture_range(root, args.range)
    elif args.branch is not None:
        capture = capture_branch(root, args.branch, base_revision=args.base)
    else:
        capture = capture_worktree(root, exclude_paths=(store.root,))
    context_ref = store.create_context_from_capture(
        capture=capture,
        request=request,
        goal=goal,
        reference_files=refs,
        baseline_ref=args.baseline,
    )
    bundle = store.context_bundle(context_ref)
    _emit(
        {"context_ref": context_ref, **bundle},
        json_output=args.json,
        human=(
            f"Created {context_ref}\n"
            f"Patch: {bundle['paths']['patch']}\n"
            f"Review focus: {bundle['review_focus']}"
        ),
    )
    return 0


def _context_show(args: argparse.Namespace) -> int:
    store, _root = _store(Path(args.repo))
    bundle = store.context_bundle(args.context)
    _emit(
        bundle,
        json_output=args.json,
        human=json.dumps(bundle, indent=2, ensure_ascii=False, allow_nan=False),
    )
    return 0


def _review_create(args: argparse.Namespace) -> int:
    store, root = _store(Path(args.repo))
    context = store.context(args.context)
    reviewer = _reviewer_metadata(args)
    assessment = _assessment_file(args)
    review_ref, version, path = store.create_review(
        context_ref=args.context,
        verdict=cast(Verdict, args.verdict),
        body=_body_text(args),
        title=args.title,
        reviewer=reviewer,
        assessment=assessment,
    )
    handout_path = (
        None
        if args.no_export
        else _export_persisted_handout(
            path,
            project_root=root,
            output=args.output,
            review_ref=review_ref,
            version=version,
        )
    )
    data = {
        "review_ref": review_ref,
        "version": version,
        "verdict": args.verdict,
        "context_ref": args.context,
        "baseline_ref": context["baseline_ref"],
        "handout_path": str(handout_path) if handout_path is not None else None,
        "record_path": str(path),
        "reviewer": asdict(reviewer) if reviewer is not None else None,
        "assessment_path": (
            str(path.with_suffix(".json")) if assessment is not None else None
        ),
    }
    location = (
        f"Handout: {handout_path}"
        if handout_path is not None
        else f"Handout not exported. Record: {path}"
    )
    _emit(
        data,
        json_output=args.json,
        human=f"Created {review_ref} v{version}. {location}",
    )
    return 0


def _review_revise(args: argparse.Namespace) -> int:
    store, root = _store(Path(args.repo))
    previous_context_ref, previous_version = store.latest_review_context(args.review)
    previous_context = store.context(previous_context_ref)
    request = _request_text(args)
    goal_override = (
        args.goal is not None
        or args.goal_file is not None
        or args.task is not None
        or args.generic
        or args.plan_version is not None
        or args.use_latest_plan
    )
    goal = (
        _goal_contract_from_args(args, root)
        if goal_override
        else deserialize_goal_contract(
            cast(dict[str, object], previous_context["goal"])
        )
    )
    if args.clear_ref and args.ref:
        raise VerdictLedgerError("--clear-ref cannot be combined with --ref")
    refs = _reference_paths(args.ref, root)
    retained_reference_descriptors = (
        cast(list[dict[str, Any]], previous_context.get("reference_descriptors", []))
        if not refs and not args.clear_ref
        else []
    )
    based_on = f"{args.review}@v{previous_version}"
    baseline_ref = args.baseline
    if baseline_ref is None:
        baseline_ref = str(previous_context["baseline_ref"])
    if args.range is not None and args.base is not None:
        raise VerdictLedgerError("--base cannot be used with --range")
    if args.base is not None and args.revision is None and args.branch is None:
        raise VerdictLedgerError("--base requires --revision or --branch")
    if args.branch is not None and args.base is None:
        raise VerdictLedgerError("--branch requires --base")
    if args.revision is not None:
        capture = capture_revision(root, args.revision, base_revision=args.base)
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            goal=goal,
            reference_files=refs,
            reference_descriptors=retained_reference_descriptors,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    elif args.range is not None:
        capture = capture_range(root, args.range)
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            goal=goal,
            reference_files=refs,
            reference_descriptors=retained_reference_descriptors,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    elif args.branch is not None:
        capture = capture_branch(root, args.branch, base_revision=args.base)
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            goal=goal,
            reference_files=refs,
            reference_descriptors=retained_reference_descriptors,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    elif args.worktree:
        capture = capture_worktree(root, exclude_paths=(store.root,))
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            goal=goal,
            reference_files=refs,
            reference_descriptors=retained_reference_descriptors,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    else:
        target = GitTarget(**cast(dict[str, Any], previous_context["target"]))
        context_ref = store.create_context(
            target=target,
            request=request,
            goal=goal,
            reference_files=refs,
            reference_descriptors=retained_reference_descriptors,
            repository_root=root,
            worktree_snapshot_ref=cast(
                str | None, previous_context.get("worktree_snapshot_ref")
            ),
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    reviewer = _reviewer_metadata(args)
    assessment = _assessment_file(args)
    review_ref, version, path = store.create_review(
        context_ref=context_ref,
        verdict=cast(Verdict, args.verdict),
        body=_body_text(args),
        title=args.title,
        review_ref=args.review,
        reviewer=reviewer,
        assessment=assessment,
    )
    handout_path = (
        None
        if args.no_export
        else _export_persisted_handout(
            path,
            project_root=root,
            output=args.output,
            review_ref=review_ref,
            version=version,
        )
    )
    location = (
        f"Handout: {handout_path}"
        if handout_path is not None
        else f"Handout not exported. Record: {path}"
    )
    context = store.context(context_ref)
    data = {
        "review_ref": review_ref,
        "version": version,
        "verdict": args.verdict,
        "context_ref": context_ref,
        "baseline_ref": context["baseline_ref"],
        "handout_path": str(handout_path) if handout_path is not None else None,
        "record_path": str(path),
        "reviewer": asdict(reviewer) if reviewer is not None else None,
        "assessment_path": (
            str(path.with_suffix(".json")) if assessment is not None else None
        ),
    }
    _emit(
        data,
        json_output=args.json,
        human=f"Created {review_ref} v{version}. {location}",
    )
    return 0


def _review_show(args: argparse.Namespace) -> int:
    store, root = _store(Path(args.repo))
    metadata, body, record_path = store.review_version(args.review, args.version)
    handout_candidate = root / record_path.name
    handout_path = (
        str(handout_candidate)
        if handout_candidate.is_file()
        and handout_candidate.read_bytes() == record_path.read_bytes()
        else None
    )
    if args.json:
        print(
            json.dumps(
                {
                    "metadata": metadata,
                    "body": body,
                    "repository_handout_path": handout_path,
                    "record_path": str(record_path),
                },
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    else:
        print(record_path.read_text(encoding="utf-8"), end="")
    return 0


def _review_export(args: argparse.Namespace) -> int:
    store, root = _store(Path(args.repo))
    metadata, _body, record_path = store.review_version(args.review, args.version)
    review_ref = str(metadata["ref"])
    version = int(cast(int, metadata["version"]))
    handout_path = _export_persisted_handout(
        record_path,
        project_root=root,
        output=args.output,
        review_ref=review_ref,
        version=version,
    )
    data = {
        "review_ref": review_ref,
        "version": version,
        "handout_path": str(handout_path),
        "record_path": str(record_path),
    }
    _emit(
        data,
        json_output=args.json,
        human=f"Exported {review_ref} v{version}. Handout: {handout_path}",
    )
    return 0


def _adjudication_findings(
    value: object,
) -> tuple[list[dict[str, str]], set[str]]:
    if not isinstance(value, list):
        raise VerdictLedgerError("adjudication findings must be a list")
    normalized: list[dict[str, str]] = []
    gold_ids: set[str] = set()
    for index, finding in enumerate(value):
        if not isinstance(finding, dict):
            raise VerdictLedgerError(
                f"adjudication findings[{index}] must be an object"
            )
        finding_id = finding.get("id")
        severity = finding.get("severity")
        title = finding.get("title")
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise VerdictLedgerError(f"adjudication findings[{index}].id is required")
        if finding_id in gold_ids:
            raise VerdictLedgerError(f"duplicate adjudicated finding id: {finding_id}")
        if not isinstance(severity, str) or severity not in {"P0", "P1", "P2", "P3"}:
            raise VerdictLedgerError(
                f"adjudication findings[{index}].severity must be P0, P1, P2, or P3"
            )
        if not isinstance(title, str) or not title.strip():
            raise VerdictLedgerError(
                f"adjudication findings[{index}].title is required"
            )
        gold_ids.add(finding_id)
        normalized.append({"id": finding_id, "severity": severity, "title": title})
    return normalized, gold_ids


def _adjudication_mappings(value: object, gold_ids: set[str]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise VerdictLedgerError("adjudication review_adjudications must be a list")
    normalized: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    for index, mapping in enumerate(value):
        if not isinstance(mapping, dict):
            raise VerdictLedgerError(
                f"adjudication review_adjudications[{index}] must be an object"
            )
        review_ref = mapping.get("review_ref")
        version = mapping.get("version")
        finding_id = mapping.get("finding_id")
        result = mapping.get("result")
        if not isinstance(review_ref, str) or not review_ref.strip():
            raise VerdictLedgerError(
                f"adjudication review_adjudications[{index}].review_ref is required"
            )
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise VerdictLedgerError(
                f"adjudication review_adjudications[{index}].version must be "
                "a positive integer"
            )
        if not isinstance(finding_id, str) or not finding_id.strip():
            raise VerdictLedgerError(
                f"adjudication review_adjudications[{index}].finding_id is required"
            )
        if not isinstance(result, str) or result not in {"match", "invalid"}:
            raise VerdictLedgerError(
                f"adjudication review_adjudications[{index}].result must be "
                "match or invalid"
            )
        mapping_key = (review_ref, version, finding_id)
        if mapping_key in seen:
            raise VerdictLedgerError(
                "duplicate review-local adjudication mapping: "
                f"{review_ref} v{version} {finding_id}"
            )
        gold_id = mapping.get("gold_id")
        if result == "match":
            if not isinstance(gold_id, str) or not gold_id:
                raise VerdictLedgerError(
                    f"adjudication review_adjudications[{index}].gold_id is "
                    "required for match"
                )
            if gold_id not in gold_ids:
                raise VerdictLedgerError(
                    f"adjudication review_adjudications[{index}] references "
                    f"unknown gold finding: {gold_id}"
                )
        elif "gold_id" in mapping:
            raise VerdictLedgerError(
                f"adjudication review_adjudications[{index}].gold_id is "
                "only valid for match"
            )
        seen.add(mapping_key)
        item: dict[str, Any] = {
            "review_ref": review_ref,
            "version": version,
            "finding_id": finding_id,
            "result": result,
        }
        if result == "match":
            item["gold_id"] = gold_id
        normalized.append(item)
    return normalized


def _load_adjudication(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VerdictLedgerError(
            f"unable to read adjudication file {path}: {exc}"
        ) from exc
    if not isinstance(value, dict) or value.get("schema_version") != 2:
        raise VerdictLedgerError("adjudication file schema_version must be 2")
    findings, gold_ids = _adjudication_findings(value.get("findings"))
    mappings = _adjudication_mappings(value.get("review_adjudications"), gold_ids)
    criteria = value.get("mandatory_criteria", [])
    if not isinstance(criteria, list) or not all(
        isinstance(item, str) and item.strip() for item in criteria
    ):
        raise VerdictLedgerError("adjudication mandatory_criteria must contain strings")
    if len(set(criteria)) != len(criteria):
        raise VerdictLedgerError("adjudication mandatory_criteria must be unique")
    expected_verdict = value.get("expected_verdict")
    if expected_verdict is not None and expected_verdict not in VERDICTS:
        raise VerdictLedgerError("adjudication expected_verdict is invalid")
    return {
        "schema_version": 2,
        "findings": findings,
        "review_adjudications": mappings,
        "mandatory_criteria": criteria,
        "expected_verdict": expected_verdict,
    }


def _ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def _comparison_metrics(
    reviews: list[dict[str, Any]], adjudication: dict[str, Any]
) -> dict[str, Any]:
    gold = {finding["id"]: finding for finding in adjudication["findings"]}
    blocking_confirmed = {
        finding_id
        for finding_id, finding in gold.items()
        if finding["severity"] in {"P0", "P1"}
    }
    mandatory_criteria = set(adjudication["mandatory_criteria"])
    expected_verdict = adjudication["expected_verdict"]
    reviews_by_ref = {review["review_ref"]: review for review in reviews}
    mappings_by_review: dict[str, dict[str, dict[str, Any]]] = {}
    for mapping in adjudication["review_adjudications"]:
        review_ref = mapping["review_ref"]
        review = reviews_by_ref.get(review_ref)
        if review is None:
            raise VerdictLedgerError(
                f"adjudication references unselected or unknown review: {review_ref}"
            )
        if mapping["version"] != review["version"]:
            raise VerdictLedgerError(
                f"adjudication references unknown version: {review_ref} "
                f"v{mapping['version']} (selected v{review['version']})"
            )
        assessment = review.get("assessment")
        if not isinstance(assessment, dict):
            raise VerdictLedgerError(
                f"adjudication references unknown local finding: {review_ref} "
                f"v{review['version']} {mapping['finding_id']}"
            )
        reported_by_id = {
            finding["id"]: finding for finding in assessment.get("findings", [])
        }
        finding_id = mapping["finding_id"]
        if finding_id not in reported_by_id:
            raise VerdictLedgerError(
                f"adjudication references unknown local finding: {review_ref} "
                f"v{review['version']} {finding_id}"
            )
        mappings_by_review.setdefault(review_ref, {})[finding_id] = mapping

    scored_reviews = 0
    unscored_reviews = 0
    reviews_missing_assessment: list[str] = []
    total_unadjudicated = 0
    model_detections: dict[str, set[str]] = {}
    model_runs: dict[str, list[set[str]]] = {}
    for review in reviews:
        assessment = review.get("assessment")
        assessment_available = assessment is not None
        if assessment is not None and not isinstance(assessment, dict):
            raise VerdictLedgerError(
                f"review assessment must be an object: {review['review_ref']}"
            )
        if isinstance(assessment, dict):
            scored_reviews += 1
            reported = assessment.get("findings", [])
            reported_by_id = {finding["id"]: finding for finding in reported}
            local_mappings = mappings_by_review.get(review["review_ref"], {})
            matched_findings = {
                finding_id: mapping
                for finding_id, mapping in local_mappings.items()
                if mapping["result"] == "match"
            }
            matched_gold = {mapping["gold_id"] for mapping in matched_findings.values()}
            detected_blockers = matched_gold & blocking_confirmed
            criterion_ids = {
                criterion["id"]
                for criterion in assessment.get("criteria", [])
                if criterion["assessment"] != "not_assessed"
            }
            complete_gold = {
                mapping["gold_id"]
                for finding_id, mapping in matched_findings.items()
                if reported_by_id[finding_id].get("location")
                and reported_by_id[finding_id].get("scenario")
                and reported_by_id[finding_id].get("validation")
            }
            invalid_blocking = sum(
                mapping["result"] == "invalid"
                and reported_by_id[finding_id]["severity"] in {"P0", "P1"}
                for finding_id, mapping in local_mappings.items()
            )
            unadjudicated = len(set(reported_by_id) - set(local_mappings))
            total_unadjudicated += unadjudicated
            review["metrics"] = {
                "blocking_detection_recall": _ratio(
                    len(detected_blockers), len(blocking_confirmed)
                ),
                "blocking_false_positives": invalid_blocking,
                "criterion_coverage": _ratio(
                    len(criterion_ids & mandatory_criteria), len(mandatory_criteria)
                ),
                "evidence_completeness": _ratio(len(complete_gold), len(matched_gold)),
                "verdict_correct": (
                    review.get("verdict") == expected_verdict
                    if expected_verdict is not None
                    else None
                ),
                "unadjudicated_findings": unadjudicated,
            }
        else:
            unscored_reviews += 1
            reviews_missing_assessment.append(review["review_ref"])
            matched_gold = set()
            review["metrics"] = {
                "blocking_detection_recall": None,
                "blocking_false_positives": None,
                "criterion_coverage": None,
                "evidence_completeness": None,
                "verdict_correct": (
                    review.get("verdict") == expected_verdict
                    if expected_verdict is not None
                    else None
                ),
                "unadjudicated_findings": None,
            }
        review["assessment_available"] = assessment_available
        reviewer = review.get("reviewer")
        model = reviewer.get("model") if isinstance(reviewer, dict) else None
        if isinstance(model, str) and model:
            model_detections.setdefault(model, set())
            if assessment_available:
                model_detections[model].update(matched_gold)
                model_runs.setdefault(model, []).append(matched_gold)

    model_metrics: dict[str, dict[str, Any]] = {}
    for model, detections in model_detections.items():
        runs = model_runs.get(model, [])
        overlaps: list[float] = []
        for left_index, left in enumerate(runs):
            for right in runs[left_index + 1 :]:
                union = left | right
                overlaps.append(len(left & right) / len(union) if union else 1.0)
        model_reviews = [
            review
            for review in reviews
            if isinstance(review.get("reviewer"), dict)
            and review["reviewer"].get("model") == model
        ]
        efficiency: dict[str, float | None] = {}
        for field in ("duration_ms", "input_tokens", "output_tokens", "cost_usd"):
            values = [
                review["reviewer"][field]
                for review in model_reviews
                if review["reviewer"].get(field) is not None
            ]
            efficiency[field] = sum(values) / len(values) if values else None
        other_models = set(model_detections) - {model}
        other_detections = (
            set().union(*(model_detections[name] for name in other_models))
            if other_models
            else set()
        )
        model_metrics[model] = {
            "confirmed_finding_stability": (
                sum(overlaps) / len(overlaps) if overlaps else None
            ),
            "unique_true_positives": len((detections & set(gold)) - other_detections),
            "scored_reviews": len(runs),
            "efficiency": efficiency,
        }
    return {
        "blocking_findings": len(blocking_confirmed),
        "scored_reviews": scored_reviews,
        "unscored_reviews": unscored_reviews,
        "reviews_missing_assessment": reviews_missing_assessment,
        "unadjudicated_findings": total_unadjudicated,
        "model_metrics": model_metrics,
    }


def _comparison_report(data: dict[str, Any]) -> str:
    context = data["context"]
    target = context["target"]
    base = target.get("base") or target.get("head", "")
    head = target.get("head", "")
    target_label = f"{base[:12]}..{head[:12]}"
    baseline = data["baseline"]
    goal = data["goal"]
    lines = [
        f"# Review comparison: {context['context_ref']}",
        "",
        f"Shared context: `{context['context_ref']}`",
        f"Target: `{target_label}`",
        f"Baseline: `{context['baseline_ref']}` `{baseline['body_sha256']}`",
        f"Task: `{goal.get('task_ref') or 'none'}`",
        "Plan: `{} {} {}`".format(
            goal.get("plan_id") or "none",
            f"v{goal['plan_version']}" if goal.get("plan_version") else "",
            goal.get("plan_hash") or "",
        ),
        "",
        "| Review | Label | Model | Effort | Verdict | Handout | Canonical record |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for review in data["reviews"]:
        reviewer = review.get("reviewer") or {}
        missing = " (metadata missing)" if review["reviewer_metadata_missing"] else ""
        row = (
            "| {ref}{missing} | {label} | {model} | {effort} | {verdict} | "
            "{handout} | {record} |"
        ).format(
            ref=review["review_ref"],
            missing=missing,
            label=reviewer.get("run_label") or "",
            model=reviewer.get("model") or "",
            effort=reviewer.get("reasoning_effort") or "",
            verdict=review["verdict"],
            handout=review.get("repository_handout_path") or "not exported",
            record=review["record_path"],
        )
        lines.append(row)
    if data.get("adjudication_metrics") is not None:
        lines.extend(["", "## Adjudication metrics", "", "```json"])
        lines.append(
            json.dumps(
                data["adjudication_metrics"],
                indent=2,
                sort_keys=True,
                allow_nan=False,
            )
        )
        lines.append("```")
    lines.extend(
        [
            "",
            (
                "This report compares recorded outputs for one shared input context. "
                "Verdict agreement alone does not establish model quality."
            ),
            "",
        ]
    )
    return "\n".join(lines)


def _write_comparison_report(
    project_root: Path, output: str, context_ref: str, report: str
) -> Path:
    requested = Path(output)
    if not requested.is_absolute():
        requested = project_root / requested
    if requested.is_dir() or output.endswith("/"):
        context_id = context_ref.split(":", 1)[-1]
        requested = requested / f"review-comparison-{context_id}.md"
    destination = requested.resolve()
    if destination.exists():
        if destination.is_file() and destination.read_text(encoding="utf-8") == report:
            return destination
        raise VerdictLedgerError(
            f"comparison export collision: {destination} already exists with "
            "different content"
        )
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        atomic_create_text(destination, report)
    except Exception as exc:
        if destination.is_file() and destination.read_text(encoding="utf-8") == report:
            return destination
        raise VerdictLedgerError(
            f"unable to write comparison report {destination}: {exc}"
        ) from exc
    return destination


def _review_compare(args: argparse.Namespace) -> int:
    store, root = _store(Path(args.repo))
    context = store.context(args.context)
    records_by_ref = {str(record["ref"]): record for record in store.list_reviews()}
    selected_refs = args.review or [
        ref
        for ref, record in records_by_ref.items()
        if record.get("context_ref") == args.context
    ]
    reviews: list[dict[str, Any]] = []
    if len(selected_refs) != len(set(selected_refs)):
        raise VerdictLedgerError("comparison review refs must be unique")
    if len(selected_refs) < 2:
        raise VerdictLedgerError("comparison requires at least two unique reviews")
    for review_ref in selected_refs:
        record = records_by_ref.get(review_ref)
        if record is None:
            raise VerdictLedgerError(f"unknown review record: {review_ref}")
        if record.get("context_ref") != args.context:
            raise VerdictLedgerError(
                f"cannot compare mixed contexts: {review_ref} uses "
                f"{record.get('context_ref')}, requested {args.context}"
            )
        version = int(cast(int, record["latest_version"]))
        metadata, _body, record_path = store.review_version(review_ref, version)
        handout_path = _known_handout_path(root, record_path)
        reviewer = metadata.get("reviewer")
        reviews.append(
            {
                "review_ref": review_ref,
                "version": version,
                "context_ref": metadata["context_ref"],
                "verdict": metadata["verdict"],
                "reviewer": reviewer,
                "reviewer_metadata_missing": not isinstance(reviewer, dict)
                or not any(value is not None for value in reviewer.values()),
                "repository_handout_path": str(handout_path) if handout_path else None,
                "record_path": str(record_path),
                "baseline_sha256": metadata["baseline_sha256"],
                "assessment": store.review_assessment(review_ref, version),
            }
        )

    baseline = store.baseline(str(context["baseline_ref"]))
    comparison_context = {
        "context_ref": args.context,
        "target": context["target"],
        "baseline_ref": context["baseline_ref"],
        "baseline_sha256": baseline["body_sha256"],
        "goal": context["goal"],
    }
    data: dict[str, Any] = {
        "shared_context": True,
        "context": comparison_context,
        "baseline": baseline,
        "goal": context["goal"],
        "reviews": reviews,
        "adjudication_metrics": None,
    }
    if args.adjudication_file is not None:
        adjudication = _load_adjudication(Path(args.adjudication_file))
        data["adjudication_metrics"] = _comparison_metrics(reviews, adjudication)
    report = _comparison_report(data)
    if args.output is not None:
        data["output_path"] = str(
            _write_comparison_report(root, args.output, args.context, report)
        )
    human = (
        f"Compared {len(reviews)} reviews for shared context {args.context}.\n" + report
    )
    _emit(data, json_output=args.json, human=human)
    return 0


def _review_list(args: argparse.Namespace) -> int:
    store, root = _store(Path(args.repo))
    records: list[dict[str, Any]] = []
    for record in store.list_reviews():
        if args.context is not None and record.get("context_ref") != args.context:
            continue
        reviewer = record.get("reviewer")
        if args.model is not None and (
            not isinstance(reviewer, dict) or reviewer.get("model") != args.model
        ):
            continue
        if args.run_label is not None and (
            not isinstance(reviewer, dict)
            or reviewer.get("run_label") != args.run_label
        ):
            continue
        review_ref = str(record["ref"])
        version = int(cast(int, record["latest_version"]))
        metadata, _body, record_path = store.review_version(review_ref, version)
        enriched = dict(record)
        enriched["review_ref"] = review_ref
        enriched["verdict"] = metadata.get("verdict", "unknown")
        enriched["reviewer"] = metadata.get("reviewer")
        enriched["record_path"] = str(record_path)
        handout_path = _known_handout_path(root, record_path)
        enriched["repository_handout_path"] = (
            str(handout_path) if handout_path else None
        )
        records.append(enriched)

    if args.json:
        print(
            json.dumps(
                records,
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
            )
        )
    else:
        for record in records:
            reviewer = record.get("reviewer")
            identity = ""
            if isinstance(reviewer, dict):
                identity = " ".join(
                    str(value)
                    for value in (reviewer.get("run_label"), reviewer.get("model"))
                    if value
                )
            suffix = f" {identity}" if identity else ""
            print(
                f"{record.get('review_ref')} v{record.get('latest_version')} "
                f"{record.get('verdict', 'unknown')}{suffix}"
            )
    return 0


def _baseline_template(args: argparse.Namespace) -> int:
    body = baseline_template()
    if args.output is None:
        if args.json:
            _emit(
                {"template": body},
                json_output=True,
                human="",
            )
        else:
            sys.stdout.write(body)
        return 0

    output = Path(args.output)
    try:
        atomic_write_text(output, body)
    except (AtomicWriteError, OSError) as exc:
        raise VerdictLedgerError(
            f"unable to write baseline template {output}: {exc}"
        ) from exc
    _emit(
        {"path": str(output.resolve())},
        json_output=args.json,
        human=f"Wrote baseline template to {output}",
    )
    return 0


def _baseline_validate(args: argparse.Namespace) -> int:
    body_path = Path(args.body_file)
    try:
        body = body_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise VerdictLedgerError(
            f"unable to read baseline body {body_path}: {exc}"
        ) from exc
    errors = validate_baseline(body)
    _emit(
        {"valid": not errors, "errors": errors},
        json_output=args.json,
        human=(
            "Baseline is structurally valid"
            if not errors
            else "Baseline is invalid:\n" + "\n".join(f"- {error}" for error in errors)
        ),
    )
    return 0 if not errors else 1


def _baseline_record(args: argparse.Namespace, *, supersedes: str | None = None) -> int:
    store, root = _store(Path(args.repo))
    sources = _reference_paths(args.source, root)
    body_path = Path(args.body_file)
    try:
        body = body_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise VerdictLedgerError(
            f"unable to read baseline body {body_path}: {exc}"
        ) from exc
    errors = validate_baseline(body)
    if errors:
        raise VerdictLedgerError("invalid baseline body: " + "; ".join(errors))

    source_revision = args.source_revision or repository_head(root)
    baseline_ref = store.create_baseline(
        request=args.request,
        source_files=sources,
        body=body,
        repository_root=root,
        repository_head=source_revision,
        supersedes=supersedes,
        activate=args.activate,
    )
    bundle = store.baseline_bundle(baseline_ref)
    result = {
        "baseline_ref": baseline_ref,
        "source_revision": bundle["metadata"]["source_revision"],
        "active": store.active_baseline_ref() == baseline_ref,
        "path": bundle["path"],
        "metadata_path": bundle["metadata_path"],
        "sources": bundle["sources"],
    }
    _emit(
        result,
        json_output=args.json,
        human=f"Created {baseline_ref}: {bundle['path']}",
    )
    return 0


def _baseline_revise(args: argparse.Namespace) -> int:
    return _baseline_record(args, supersedes=args.baseline)


def _baseline_show(args: argparse.Namespace) -> int:
    if args.active and args.baseline is not None:
        raise VerdictLedgerError("provide a baseline reference or --active, not both")
    store, _root = _store(Path(args.repo))
    baseline_ref = store.active_baseline_ref() if args.active else args.baseline
    if baseline_ref is None:
        raise VerdictLedgerError("no active baseline exists")
    bundle = store.baseline_bundle(baseline_ref)
    if args.json:
        _emit(
            {
                "metadata": bundle["metadata"],
                "path": bundle["path"],
                "metadata_path": bundle["metadata_path"],
            },
            json_output=True,
            human="",
        )
    else:
        sys.stdout.write(Path(bundle["path"]).read_text(encoding="utf-8"))
    return 0


def _baseline_list(args: argparse.Namespace) -> int:
    store, _root = _store(Path(args.repo))
    records = store.list_baselines()
    _emit(
        {"active_ref": store.active_baseline_ref(), "records": records},
        json_output=args.json,
        human=(
            "No baselines"
            if not records
            else "\n".join(str(record["ref"]) for record in records)
        ),
    )
    return 0


def _baseline_activate(args: argparse.Namespace) -> int:
    store, _root = _store(Path(args.repo))
    index = store.activate_baseline(args.baseline)
    _emit(
        {"active_ref": index["active_ref"]},
        json_output=args.json,
        human=f"Activated {index['active_ref']}",
    )
    return 0


def _init(args: argparse.Namespace) -> int:
    paths = initialize_project(
        Path(args.repo),
        project_name=args.project_name,
        data_storage=cast(StorageKind, args.data_storage),
        external_root=args.external_root,
        local_storage_override=args.local_storage_override,
    )
    ArtifactStore(paths.data_path)
    data = {
        "project_root": str(paths.project_root),
        "project_uuid": paths.project_uuid,
        "manifest_path": str(paths.manifest_path),
        "config_path": str(paths.config_path),
        "config_root": str(paths.config_root),
        "data_path": str(paths.data_path),
        "cache_path": str(paths.cache_path),
    }
    _emit(
        data,
        json_output=args.json,
        human=f"Initialized verdictledger at {paths.data_path}",
    )
    return 0


def _path(args: argparse.Namespace) -> int:
    paths = load_project_paths(Path(args.repo))
    _emit(
        {"data_path": str(paths.data_path), "cache_path": str(paths.cache_path)},
        json_output=args.json,
        human=str(paths.data_path),
    )
    return 0


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--repo",
        default=".",
        help="repository path (default: current directory)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit machine-readable JSON"
    )


def _add_request(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--request", help="optional review-focus text")
    group.add_argument("--request-file", help="file containing optional review focus")
    parser.add_argument(
        "--ref",
        action="append",
        default=[],
        help="reference file; repeat for multiple files",
    )


def _add_goal_source(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--goal", help="inline change goal")
    group.add_argument("--goal-file", help="file containing the change goal")
    group.add_argument("--task", help="Taskledger task reference or active")
    group.add_argument(
        "--generic",
        action="store_true",
        help="perform a generic code review without task-compliance evaluation",
    )
    plan_group = parser.add_mutually_exclusive_group()
    plan_group.add_argument(
        "--plan-version", type=int, help="explicit Taskledger plan version"
    )
    plan_group.add_argument(
        "--use-latest-plan",
        action="store_true",
        help="explicitly use the latest Taskledger plan instead of the accepted plan",
    )


def _goal_contract_from_args(
    args: argparse.Namespace, repository_root: Path
) -> GoalContract:
    if args.task is not None:
        return resolve_task_goal(
            repository_root,
            args.task,
            plan_version=args.plan_version,
            use_latest_plan=args.use_latest_plan,
        )
    if args.plan_version is not None or args.use_latest_plan:
        raise VerdictLedgerError("--plan-version and --use-latest-plan require --task")
    return resolve_goal_contract(
        inline=args.goal,
        goal_file=args.goal_file,
        generic=args.generic,
    )


def _add_body(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--body", help="Markdown review body")
    group.add_argument("--body-file", help="file containing the Markdown review body")
    parser.add_argument("--verdict", required=True, choices=VERDICTS)
    parser.add_argument("--title")


def _add_review_export_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--output", help="export handout to this file or directory")
    group.add_argument(
        "--no-export",
        action="store_true",
        help="persist the canonical record without a repository handout",
    )


def _add_review_metadata_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--run-label")
    parser.add_argument("--reviewer-provider")
    parser.add_argument("--reviewer-model")
    parser.add_argument("--reviewer-effort")
    parser.add_argument("--reviewer-harness")
    parser.add_argument("--reviewer-session-id")
    parser.add_argument("--reviewer-skill-sha256")
    parser.add_argument("--reviewer-harness-version")
    parser.add_argument("--reviewer-duration-ms", type=int)
    parser.add_argument("--reviewer-input-tokens", type=int)
    parser.add_argument("--reviewer-output-tokens", type=int)
    parser.add_argument("--reviewer-cost-usd", type=float)
    parser.add_argument("--assessment-file")


def _add_baseline_record_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--request", required=True, help="baseline learning request")
    parser.add_argument(
        "--source-revision",
        help="Git revision used to read tracked baseline sources (defaults to HEAD)",
    )
    parser.add_argument(
        "--source", action="append", default=[], help="source file; repeat as needed"
    )
    parser.add_argument(
        "--body-file", required=True, help="validated baseline Markdown"
    )
    activation = parser.add_mutually_exclusive_group()
    activation.add_argument("--activate", dest="activate", action="store_true")
    activation.add_argument("--no-activate", dest="activate", action="store_false")
    parser.set_defaults(activate=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="verdictledger")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    init_parser = sub.add_parser("init", help="register and initialize verdictledger")
    _add_common(init_parser)
    init_parser.add_argument("--project-name")
    init_parser.add_argument(
        "--data-storage",
        choices=("external", "user-data", "project"),
        default=DEFAULT_DATA_STORAGE,
    )
    init_parser.add_argument("--external-root", default=DEFAULT_EXTERNAL_ROOT)
    init_parser.add_argument("--local-storage-override", action="store_true")
    init_parser.set_defaults(handler=_init)

    baseline_parser = sub.add_parser(
        "baseline", help="create and manage learned review baselines"
    )
    baseline_sub = baseline_parser.add_subparsers(
        dest="baseline_command", required=True
    )

    template_parser = baseline_sub.add_parser(
        "template", help="print the baseline template"
    )
    template_parser.add_argument("--output", help="write template to a file")
    template_parser.add_argument("--json", action="store_true")
    template_parser.set_defaults(handler=_baseline_template)

    validate_parser = baseline_sub.add_parser(
        "validate", help="check baseline Markdown structure"
    )
    validate_parser.add_argument("--body-file", required=True)
    validate_parser.add_argument("--json", action="store_true")
    validate_parser.set_defaults(handler=_baseline_validate)

    baseline_create = baseline_sub.add_parser("create", help="create a baseline")
    _add_common(baseline_create)
    _add_baseline_record_options(baseline_create)
    baseline_create.set_defaults(handler=_baseline_record)

    baseline_revise = baseline_sub.add_parser(
        "revise", help="create a new baseline version"
    )
    baseline_revise.add_argument("baseline")
    _add_common(baseline_revise)
    _add_baseline_record_options(baseline_revise)
    baseline_revise.set_defaults(handler=_baseline_revise)

    baseline_show = baseline_sub.add_parser("show", help="show a baseline")
    baseline_show.add_argument("baseline", nargs="?")
    baseline_show.add_argument("--active", action="store_true")
    _add_common(baseline_show)
    baseline_show.set_defaults(handler=_baseline_show)

    baseline_list = baseline_sub.add_parser("list", help="list baselines")
    _add_common(baseline_list)
    baseline_list.set_defaults(handler=_baseline_list)

    baseline_activate = baseline_sub.add_parser("activate", help="activate a baseline")
    baseline_activate.add_argument("baseline")
    _add_common(baseline_activate)
    baseline_activate.set_defaults(handler=_baseline_activate)
    path_parser = sub.add_parser("path", help="print the resolved data path")
    _add_common(path_parser)
    path_parser.set_defaults(handler=_path)

    context_parser = sub.add_parser(
        "context", help="capture and inspect review context"
    )
    context_sub = context_parser.add_subparsers(dest="context_command", required=True)
    context_create = context_sub.add_parser(
        "create", help="ingest request, refs, and changes"
    )
    _add_common(context_create)
    target = context_create.add_mutually_exclusive_group(required=True)
    target.add_argument("--revision", help="commit-ish to review")
    target.add_argument("--range", help="two-dot or three-dot commit range")
    target.add_argument("--branch", help="branch to compare against --base")
    context_create.add_argument(
        "--base", help="optional revision diff base or explicit branch base"
    )
    context_create.add_argument("--baseline", help="baseline to pin for this context")
    target.add_argument(
        "--worktree", action="store_true", help="review local file changes"
    )
    _add_request(context_create)
    _add_goal_source(context_create)
    context_create.set_defaults(handler=_context_create)

    context_show = context_sub.add_parser("show", help="show a captured context")
    _add_common(context_show)
    context_show.add_argument("context")
    context_show.set_defaults(handler=_context_show)

    review_parser = sub.add_parser("review", help="create and inspect review documents")
    review_sub = review_parser.add_subparsers(dest="review_command", required=True)

    review_create = review_sub.add_parser(
        "create", help="create a first review version"
    )
    _add_common(review_create)
    review_create.add_argument("--context", required=True)
    _add_body(review_create)
    _add_review_export_options(review_create)
    _add_review_metadata_options(review_create)
    review_create.set_defaults(handler=_review_create)

    review_revise = review_sub.add_parser("revise", help="create a new review version")
    _add_common(review_revise)
    review_revise.add_argument("review")
    target2 = review_revise.add_mutually_exclusive_group()
    target2.add_argument("--revision", help="capture a replacement commit-ish")
    target2.add_argument("--range", help="capture a replacement commit range")
    target2.add_argument("--branch", help="capture a replacement branch")
    target2.add_argument(
        "--worktree", action="store_true", help="capture current local changes"
    )
    review_revise.add_argument(
        "--base", help="optional revision diff base or explicit branch base"
    )
    review_revise.add_argument("--baseline", help="override the prior context baseline")
    review_revise.add_argument(
        "--clear-ref",
        action="store_true",
        help="intentionally remove all references from the revised context",
    )
    _add_request(review_revise)
    _add_goal_source(review_revise)
    _add_body(review_revise)
    _add_review_export_options(review_revise)
    _add_review_metadata_options(review_revise)
    review_revise.set_defaults(handler=_review_revise)

    review_show = review_sub.add_parser("show", help="print one review document")
    _add_common(review_show)
    review_show.add_argument("review")
    review_show.add_argument("--version", type=int)
    review_show.set_defaults(handler=_review_show)

    review_export = review_sub.add_parser(
        "export", help="export a stored review handout"
    )
    _add_common(review_export)
    review_export.add_argument("review")
    review_export.add_argument("--version", type=int)
    review_export.add_argument(
        "--output", help="export handout to this file or directory"
    )
    review_export.set_defaults(handler=_review_export)
    review_compare = review_sub.add_parser(
        "compare", help="compare independent reviews of one context"
    )
    _add_common(review_compare)
    review_compare.add_argument("--context", required=True)
    review_compare.add_argument(
        "--review",
        action="append",
        default=[],
        help="review to include; repeat as needed",
    )
    review_compare.add_argument("--adjudication-file")
    review_compare.add_argument("--output", help="write a Markdown comparison report")
    review_compare.set_defaults(handler=_review_compare)

    review_list = review_sub.add_parser("list", help="list review records")
    _add_common(review_list)
    review_list.add_argument("--context")
    review_list.add_argument("--model")
    review_list.add_argument("--run-label")
    review_list.set_defaults(handler=_review_list)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except VerdictLedgerError as exc:
        print(f"verdictledger: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001
        print(f"verdictledger: unexpected error: {exc}", file=sys.stderr)
        return 2
