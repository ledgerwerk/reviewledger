"""Command-line interface for agent-driven review capture."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from ledgercore import AtomicWriteError, atomic_write_text

from reviewledger import __version__
from reviewledger.baseline import baseline_template, validate_baseline
from reviewledger.errors import ReviewLedgerError
from reviewledger.git import (
    capture_branch,
    capture_range,
    capture_revision,
    capture_worktree,
    repository_head,
)
from reviewledger.models import Verdict
from reviewledger.project import initialize_project, load_project_paths
from reviewledger.storage import ArtifactStore

VERDICTS = ("accept", "request-changes", "blocked", "needs-review")


def _store(repo: Path) -> tuple[ArtifactStore, Path]:
    paths = load_project_paths(repo)
    return ArtifactStore(paths.data_path), paths.project_root


def _request_text(args: argparse.Namespace) -> str:
    if args.request is not None:
        return str(args.request)
    if args.request_file is not None:
        try:
            return Path(args.request_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise ReviewLedgerError(
                f"unable to read request file {args.request_file}: {exc}"
            ) from exc
    raise ReviewLedgerError("a request or request file is required")


def _body_text(args: argparse.Namespace) -> str:
    if args.body is not None:
        return str(args.body)
    if args.body_file is not None:
        try:
            return Path(args.body_file).read_text(encoding="utf-8")
        except OSError as exc:
            raise ReviewLedgerError(
                f"unable to read body file {args.body_file}: {exc}"
            ) from exc
    raise ReviewLedgerError("a review body or body file is required")


def _reference_paths(values: Sequence[str], root: Path) -> list[Path]:
    paths: list[Path] = []
    for value in values:
        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = candidate.resolve()
        if not candidate.is_file():
            raise ReviewLedgerError(f"reference file does not exist: {value}")
        paths.append(candidate)
    return paths


def _emit(data: MappingLike, *, json_output: bool, human: str) -> None:
    if json_output:
        print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        print(human)


MappingLike = dict[str, Any]


def _context_create(args: argparse.Namespace) -> int:
    repo = Path(args.repo)
    store, root = _store(repo)
    request = _request_text(args)
    refs = _reference_paths(args.ref, root)
    if args.range is not None and args.base is not None:
        raise ReviewLedgerError("--base cannot be used with --range")
    if args.base is not None and args.revision is None and args.branch is None:
        raise ReviewLedgerError("--base requires --revision or --branch")
    if args.branch is not None and args.base is None:
        raise ReviewLedgerError("--branch requires --base")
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
            f"Request: {bundle['paths']['request']}"
        ),
    )
    return 0


def _context_show(args: argparse.Namespace) -> int:
    store, _root = _store(Path(args.repo))
    bundle = store.context_bundle(args.context)
    _emit(
        bundle,
        json_output=args.json,
        human=json.dumps(bundle, indent=2, ensure_ascii=False),
    )
    return 0


def _review_create(args: argparse.Namespace) -> int:
    store, _root = _store(Path(args.repo))
    context = store.context(args.context)
    review_ref, version, path = store.create_review(
        context_ref=args.context,
        verdict=cast(Verdict, args.verdict),
        body=_body_text(args),
        title=args.title,
    )
    data = {
        "review_ref": review_ref,
        "version": version,
        "verdict": args.verdict,
        "context_ref": args.context,
        "baseline_ref": context["baseline_ref"],
        "handout_path": str(path),
        "path": str(path),
    }
    _emit(
        data,
        json_output=args.json,
        human=f"Created {review_ref} v{version}: {path}",
    )
    return 0


def _review_revise(args: argparse.Namespace) -> int:
    store, root = _store(Path(args.repo))
    previous_context_ref, previous_version = store.latest_review_context(args.review)
    previous_context = store.context(previous_context_ref)
    request = _request_text(args)
    refs = _reference_paths(args.ref, root)
    based_on = f"{args.review}@v{previous_version}"
    baseline_ref = args.baseline
    if baseline_ref is None:
        baseline_ref = str(previous_context["baseline_ref"])
    if args.range is not None and args.base is not None:
        raise ReviewLedgerError("--base cannot be used with --range")
    if args.base is not None and args.revision is None and args.branch is None:
        raise ReviewLedgerError("--base requires --revision or --branch")
    if args.branch is not None and args.base is None:
        raise ReviewLedgerError("--branch requires --base")
    if args.revision is not None:
        capture = capture_revision(root, args.revision, base_revision=args.base)
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            reference_files=refs,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    elif args.range is not None:
        capture = capture_range(root, args.range)
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            reference_files=refs,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    elif args.branch is not None:
        capture = capture_branch(root, args.branch, base_revision=args.base)
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            reference_files=refs,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    elif args.worktree:
        capture = capture_worktree(root, exclude_paths=(store.root,))
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            reference_files=refs,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    else:
        context_ref = store.create_context(
            change_ref=str(previous_context["change_ref"]),
            request=request,
            reference_files=refs,
            repository_root=root,
            baseline_ref=baseline_ref,
            based_on_review=based_on,
        )
    review_ref, version, path = store.create_review(
        context_ref=context_ref,
        verdict=cast(Verdict, args.verdict),
        body=_body_text(args),
        title=args.title,
        review_ref=args.review,
    )
    context = store.context(context_ref)
    data = {
        "review_ref": review_ref,
        "version": version,
        "verdict": args.verdict,
        "context_ref": context_ref,
        "baseline_ref": context["baseline_ref"],
        "handout_path": str(path),
        "path": str(path),
    }
    _emit(
        data,
        json_output=args.json,
        human=f"Created {review_ref} v{version}: {path}",
    )
    return 0


def _review_show(args: argparse.Namespace) -> int:
    store, _root = _store(Path(args.repo))
    metadata, body, path = store.review_version(args.review, args.version)
    if args.json:
        print(
            json.dumps(
                {
                    "metadata": metadata,
                    "body": body,
                    "handout_path": str(path),
                    "path": str(path),
                },
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
            )
        )
    else:
        print(path.read_text(encoding="utf-8"), end="")
    return 0


def _review_list(args: argparse.Namespace) -> int:
    store, _root = _store(Path(args.repo))
    records = store.list_reviews()
    if args.json:
        print(json.dumps(records, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for record in records:
            latest = record.get("latest_version")
            versions = record.get("versions", [])
            verdict = versions[-1].get("verdict") if versions else "unknown"
            print(f"{record.get('ref')} v{latest} {verdict}")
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
        raise ReviewLedgerError(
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
        raise ReviewLedgerError(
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
        raise ReviewLedgerError(
            f"unable to read baseline body {body_path}: {exc}"
        ) from exc
    errors = validate_baseline(body)
    if errors:
        raise ReviewLedgerError("invalid baseline body: " + "; ".join(errors))

    baseline_ref = store.create_baseline(
        request=args.request,
        source_files=sources,
        body=body,
        repository_root=root,
        repository_head=repository_head(root),
        supersedes=supersedes,
        activate=args.activate,
    )
    bundle = store.baseline_bundle(baseline_ref)
    result = {
        "baseline_ref": baseline_ref,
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
        raise ReviewLedgerError("provide a baseline reference or --active, not both")
    store, _root = _store(Path(args.repo))
    baseline_ref = store.active_baseline_ref() if args.active else args.baseline
    if baseline_ref is None:
        raise ReviewLedgerError("no active baseline exists")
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
    )
    ArtifactStore(paths.data_path)
    data = {
        "project_root": str(paths.project_root),
        "project_uuid": paths.project_uuid,
        "manifest_path": str(paths.manifest_path),
        "config_path": str(paths.config_path),
        "config_root": str(paths.config_root),
        "data_path": str(paths.data_path),
    }
    _emit(
        data,
        json_output=args.json,
        human=f"Initialized reviewledger at {paths.data_path}",
    )
    return 0


def _path(args: argparse.Namespace) -> int:
    paths = load_project_paths(Path(args.repo))
    _emit(
        {"data_path": str(paths.data_path)},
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
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--request", help="exact review request text")
    group.add_argument("--request-file", help="file containing the review request")
    parser.add_argument(
        "--ref",
        action="append",
        default=[],
        help="reference file to ingest; repeat for multiple files",
    )


def _add_body(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--body", help="Markdown review body")
    group.add_argument("--body-file", help="file containing the Markdown review body")
    parser.add_argument("--verdict", required=True, choices=VERDICTS)
    parser.add_argument("--title")


def _add_baseline_record_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--request", required=True, help="baseline learning request")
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
    parser = argparse.ArgumentParser(prog="reviewledger")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    init_parser = sub.add_parser("init", help="register and initialize reviewledger")
    _add_common(init_parser)
    init_parser.add_argument("--project-name")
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
    _add_request(review_revise)
    _add_body(review_revise)
    review_revise.set_defaults(handler=_review_revise)

    review_show = review_sub.add_parser("show", help="print one review document")
    _add_common(review_show)
    review_show.add_argument("review")
    review_show.add_argument("--version", type=int)
    review_show.set_defaults(handler=_review_show)

    review_list = review_sub.add_parser("list", help="list review records")
    _add_common(review_list)
    review_list.set_defaults(handler=_review_list)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except ReviewLedgerError as exc:
        print(f"reviewledger: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"reviewledger: unexpected error: {exc}", file=sys.stderr)
        return 2
