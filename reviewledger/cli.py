"""Command-line interface for agent-driven review capture."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence, cast

from reviewledger import __version__
from reviewledger.errors import ReviewLedgerError
from reviewledger.git import capture_revision, capture_worktree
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
    if args.revision is None and args.base is not None:
        raise ReviewLedgerError("--base requires --revision")
    capture = (
        capture_revision(root, args.revision, base_revision=args.base)
        if args.revision is not None
        else capture_worktree(root, exclude_paths=(store.root,))
    )
    context_ref = store.create_context_from_capture(
        capture=capture,
        request=request,
        reference_files=refs,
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
    if args.revision is None and args.base is not None:
        raise ReviewLedgerError("--base requires --revision")
    if args.revision is not None:
        capture = capture_revision(
            root, args.revision, base_revision=args.base
        )
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            reference_files=refs,
            based_on_review=based_on,
        )
    elif args.worktree:
        capture = capture_worktree(root, exclude_paths=(store.root,))
        context_ref = store.create_context_from_capture(
            capture=capture,
            request=request,
            reference_files=refs,
            based_on_review=based_on,
        )
    else:
        context_ref = store.create_context(
            change_ref=str(previous_context["change_ref"]),
            request=request,
            reference_files=refs,
            repository_root=root,
            based_on_review=based_on,
        )
    review_ref, version, path = store.create_review(
        context_ref=context_ref,
        verdict=cast(Verdict, args.verdict),
        body=_body_text(args),
        title=args.title,
        review_ref=args.review,
    )
    data = {
        "review_ref": review_ref,
        "version": version,
        "verdict": args.verdict,
        "context_ref": context_ref,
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
                {"metadata": metadata, "body": body, "path": str(path)},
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


def _init(args: argparse.Namespace) -> int:
    paths = initialize_project(
        Path(args.repo),
        project_name=args.project_name,
        storage=args.storage,
        external_root=args.external_root,
    )
    data = {
        "project_root": str(paths.project_root),
        "project_uuid": paths.project_uuid,
        "manifest_path": str(paths.manifest_path),
        "config_path": str(paths.config_path),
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reviewledger")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    init_parser = sub.add_parser("init", help="register and initialize reviewledger")
    _add_common(init_parser)
    init_parser.add_argument("--project-name")
    init_parser.add_argument(
        "--storage",
        choices=("project", "external", "user-data"),
        default="project",
    )
    init_parser.add_argument("--external-root")
    init_parser.set_defaults(handler=_init)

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
    context_create.add_argument(
        "--base", help="optional base commit for a PR or multi-commit range"
    )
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
    review_revise.add_argument(
        "--base", help="optional base commit for the replacement revision"
    )
    target2.add_argument(
        "--worktree", action="store_true", help="capture current local changes"
    )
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
