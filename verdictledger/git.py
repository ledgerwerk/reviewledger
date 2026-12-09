"""Read-only Git capture for commits and local worktrees."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable
from pathlib import Path

from verdictledger.errors import VerdictLedgerGitError
from verdictledger.handout_names import is_review_handout_name
from verdictledger.models import CapturedFile, ChangeCapture, GitTarget


def _git(
    repository: Path,
    args: list[str],
    *,
    allowed_returncodes: tuple[int, ...] = (0,),
) -> str:
    command = ["git", "-C", str(repository), *args]
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise VerdictLedgerGitError(f"unable to execute git: {exc}") from exc
    if result.returncode not in allowed_returncodes:
        detail = result.stderr.strip() or result.stdout.strip() or "git failed"
        raise VerdictLedgerGitError(f"{' '.join(command)}: {detail}")
    return result.stdout


def find_repository_root(start: Path) -> Path:
    """Return the containing Git worktree root."""
    candidate = start if start.is_dir() else start.parent
    output = _git(candidate, ["rev-parse", "--show-toplevel"]).strip()
    if not output:
        raise VerdictLedgerGitError(f"no Git repository found from {start}")
    return Path(output).resolve()


def repository_head(repository: Path) -> str:
    """Return the repository's current commit SHA."""
    root = find_repository_root(repository)
    head = _git(root, ["rev-parse", "--verify", "HEAD^{commit}"]).strip()
    if not head:
        raise VerdictLedgerGitError(f"repository has no current commit: {root}")
    return head


def _changed_lines(text: str) -> tuple[str, ...]:
    return tuple(line for line in text.splitlines() if line.strip())


def resolve_commit(repository: Path, revision: str) -> str:
    root = find_repository_root(repository)
    resolved = _git(root, ["rev-parse", "--verify", f"{revision}^{{commit}}"])
    return resolved.strip()


def merge_base(repository: Path, base_revision: str, head_revision: str) -> str:
    root = find_repository_root(repository)
    base = resolve_commit(root, base_revision)
    head = resolve_commit(root, head_revision)
    return _git(root, ["merge-base", base, head]).strip()


def _parse_range(expression: str) -> tuple[str, str, bool]:
    if expression.count("...") == 1:
        base_ref, head_ref = expression.split("...", maxsplit=1)
        if (
            not base_ref
            or not head_ref
            or base_ref.endswith(".")
            or head_ref.startswith(".")
            or ".." in base_ref
            or ".." in head_ref
        ):
            raise VerdictLedgerGitError(
                f"malformed Git range expression: {expression!r}"
            )
        return base_ref, head_ref, True
    if expression.count("..") == 1:
        base_ref, head_ref = expression.split("..", maxsplit=1)
        if (
            not base_ref
            or not head_ref
            or base_ref.endswith(".")
            or head_ref.startswith(".")
        ):
            raise VerdictLedgerGitError(
                f"malformed Git range expression: {expression!r}"
            )
        return base_ref, head_ref, False
    raise VerdictLedgerGitError(f"malformed Git range expression: {expression!r}")


def _committed_artifacts(root: Path, base: str, head: str) -> tuple[str, str, str, str]:
    patch = _git(
        root,
        [
            "diff",
            "--binary",
            "--find-renames",
            "--find-copies",
            base,
            head,
            "--",
        ],
    )
    status = _git(
        root,
        ["diff", "--name-status", "--find-renames", base, head, "--"],
    )
    stat = _git(root, ["diff", "--stat", base, head, "--"])
    commits = _git(
        root,
        [
            "log",
            "--reverse",
            "--format=%H%x09%P%x09%an%x09%aI%x09%s",
            f"{base}..{head}",
        ],
    )
    return patch, status, stat, commits


def capture_revision(
    repository: Path,
    revision: str,
    *,
    base_revision: str | None = None,
) -> ChangeCapture:
    """Capture a revision diff, defaulting to its first parent as the base."""
    root = find_repository_root(repository)
    full = resolve_commit(root, revision)
    info = _git(
        root,
        ["show", "-s", "--format=%H%n%P%n%an%n%aI%n%s", full],
    ).splitlines()
    if len(info) < 5:
        raise VerdictLedgerGitError(f"unable to read commit metadata for {revision}")
    parents = info[1].split()
    base: str | None
    base_ref: str | None
    if base_revision is not None:
        base = resolve_commit(root, base_revision)
        base_ref = base_revision
    else:
        base = parents[0] if parents else None
        base_ref = base
    if base is None:
        patch = _git(
            root,
            [
                "show",
                "--format=",
                "--binary",
                "--find-renames",
                "--find-copies",
                full,
            ],
        )
        status = _git(
            root,
            [
                "diff-tree",
                "--root",
                "--no-commit-id",
                "--name-status",
                "-r",
                "--find-renames",
                full,
            ],
        )
        stat = _git(
            root,
            ["diff-tree", "--root", "--stat", "--no-commit-id", "-r", full],
        )
        commits = _git(
            root,
            [
                "log",
                "--reverse",
                "--format=%H%x09%P%x09%an%x09%aI%x09%s",
                full,
            ],
        )
    else:
        patch, status, stat, commits = _committed_artifacts(root, base, full)
    return ChangeCapture(
        kind="revision",
        repository_root=root,
        target=revision,
        base=base,
        head=full,
        patch=patch,
        status=status,
        stat=stat,
        commits=commits,
        changed_files=_changed_lines(status),
        author=info[2],
        authored_at=info[3],
        subject=info[4],
        base_ref=base_ref,
        head_ref=revision,
    )


def capture_range(repository: Path, expression: str) -> ChangeCapture:
    """Capture a two-dot or three-dot committed range."""
    root = find_repository_root(repository)
    base_ref, head_ref, three_dot = _parse_range(expression)
    left = resolve_commit(root, base_ref)
    head = resolve_commit(root, head_ref)
    if three_dot:
        resolved_base = merge_base(root, left, head)
        merge_base_sha: str | None = resolved_base
    else:
        resolved_base = left
        merge_base_sha = None
    patch, status, stat, commits = _committed_artifacts(root, resolved_base, head)
    return ChangeCapture(
        kind="range",
        repository_root=root,
        target=expression,
        base=resolved_base,
        head=head,
        patch=patch,
        status=status,
        stat=stat,
        commits=commits,
        changed_files=_changed_lines(status),
        base_ref=base_ref,
        head_ref=head_ref,
        merge_base=merge_base_sha,
    )


def capture_branch(
    repository: Path,
    branch: str,
    *,
    base_revision: str,
) -> ChangeCapture:
    """Capture a branch relative to the merge base with an explicit base ref."""
    root = find_repository_root(repository)
    head = resolve_commit(root, branch)
    base_commit = resolve_commit(root, base_revision)
    resolved_base = merge_base(root, base_commit, head)
    patch, status, stat, commits = _committed_artifacts(root, resolved_base, head)
    return ChangeCapture(
        kind="branch",
        repository_root=root,
        target=branch,
        base=resolved_base,
        head=head,
        patch=patch,
        status=status,
        changed_files=_changed_lines(status),
        stat=stat,
        commits=commits,
        base_ref=base_revision,
        head_ref=branch,
        merge_base=resolved_base,
    )


def _read_untracked(root: Path, relative: str) -> CapturedFile:
    path = root / relative
    if path.is_symlink():
        return CapturedFile(
            relative_path=relative,
            content=os.readlink(path).encode("utf-8", errors="surrogateescape"),
            is_symlink=True,
        )
    try:
        return CapturedFile(relative_path=relative, content=path.read_bytes())
    except OSError as exc:
        raise VerdictLedgerGitError(
            f"unable to read untracked file {relative}: {exc}"
        ) from exc


def _worktree_pathspecs(root: Path, exclude_paths: Iterable[Path]) -> list[str]:
    excludes = {".ledger/ledger.toml", ".ledger/verdictledger/**"}
    for path in exclude_paths:
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(root).as_posix()
        except ValueError:
            continue
        excludes.add(f"{relative}/**" if resolved.is_dir() else relative)
    tracked_and_untracked = _git(
        root, ["ls-files", "--cached", "--others", "--exclude-standard", "-z"]
    )
    excludes.update(
        relative
        for relative in tracked_and_untracked.split("\0")
        if relative and "/" not in relative and is_review_handout_name(relative)
    )
    return [
        ".",
        *(f":(exclude,top){item}" for item in sorted(excludes)),
    ]


def capture_worktree(
    repository: Path,
    *,
    exclude_paths: Iterable[Path] = (),
) -> ChangeCapture:
    """Capture staged, unstaged, and untracked changes relative to HEAD.

    Tool-owned verdictledger files are excluded to prevent a review snapshot from
    recursively ingesting earlier review records. Additional resolved storage
    paths can be supplied for custom in-repository mounts.
    """
    root = find_repository_root(repository)
    head = _git(root, ["rev-parse", "--verify", "HEAD^{commit}"]).strip()
    pathspecs = _worktree_pathspecs(root, exclude_paths)
    patch = _git(
        root,
        ["diff", "--binary", "--find-renames", "HEAD", "--", *pathspecs],
    )
    stat = _git(root, ["diff", "--stat", "HEAD", "--", *pathspecs])
    status = _git(
        root,
        ["status", "--short", "--untracked-files=all", "--", *pathspecs],
    )
    untracked_output = _git(
        root,
        ["ls-files", "--others", "--exclude-standard", "-z", "--", *pathspecs],
    )
    untracked_names = tuple(name for name in untracked_output.split("\0") if name)
    untracked = tuple(_read_untracked(root, name) for name in untracked_names)
    return ChangeCapture(
        kind="worktree",
        repository_root=root,
        target="WORKTREE",
        base=head,
        head=head,
        patch=patch,
        status=status,
        stat=stat,
        commits="",
        changed_files=_changed_lines(status),
        untracked_files=untracked,
        base_ref="HEAD",
        head_ref="HEAD",
        captured_head=head,
    )


def render_target_evidence(repository: Path, target: GitTarget) -> dict[str, str]:
    """Regenerate committed-target evidence from its pinned Git object IDs."""
    root = find_repository_root(repository)
    if target.base is not None:
        patch, status, stat, commits = _committed_artifacts(
            root, target.base, target.head
        )
        return {
            "patch": patch,
            "status": status,
            "stat": stat,
            "commits": commits,
        }

    patch = _git(
        root,
        [
            "show",
            "--format=",
            "--binary",
            "--find-renames",
            "--find-copies",
            target.head,
        ],
    )
    status = _git(
        root,
        [
            "diff-tree",
            "--root",
            "--no-commit-id",
            "--name-status",
            "-r",
            "--find-renames",
            target.head,
        ],
    )
    stat = _git(
        root, ["diff-tree", "--root", "--stat", "--no-commit-id", "-r", target.head]
    )
    commits = _git(
        root,
        [
            "log",
            "--reverse",
            "--format=%H%x09%P%x09%an%x09%aI%x09%s",
            target.head,
        ],
    )
    return {"patch": patch, "status": status, "stat": stat, "commits": commits}


def git_blob_descriptor(
    path: Path, revision: str, *, repository: Path
) -> dict[str, str] | None:
    """Return an immutable Git-blob reference when path exists at revision."""
    root = find_repository_root(repository)
    resolved = path.resolve()
    try:
        relative = resolved.relative_to(root).as_posix()
    except ValueError:
        return None
    if not relative or relative.startswith("../"):
        return None
    try:
        blob = _git(root, ["rev-parse", "--verify", f"{revision}:{relative}"]).strip()
        object_type = _git(root, ["cat-file", "-t", blob]).strip()
    except VerdictLedgerGitError:
        return None
    if object_type != "blob":
        return None
    return {"kind": "git-blob", "path": relative, "commit": revision, "blob": blob}


def read_git_blob(descriptor: dict[str, str], *, repository: Path) -> bytes:
    """Read exact bytes from the immutable blob named by a descriptor."""
    if descriptor.get("kind") != "git-blob":
        raise VerdictLedgerGitError("reference descriptor is not a Git blob")
    blob = descriptor.get("blob")
    if not blob:
        raise VerdictLedgerGitError("Git blob descriptor has no blob object ID")
    root = find_repository_root(repository)
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "cat-file", "blob", blob],
            check=False,
            capture_output=True,
        )
    except OSError as exc:
        raise VerdictLedgerGitError(f"unable to execute git: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise VerdictLedgerGitError(
            f"unable to read Git blob {blob}: {detail or 'git failed'}"
        )
    return result.stdout
