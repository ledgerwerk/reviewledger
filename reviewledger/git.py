"""Read-only Git capture for commits and local worktrees."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterable
from pathlib import Path

from reviewledger.errors import ReviewLedgerGitError
from reviewledger.models import CapturedFile, ChangeCapture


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
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise ReviewLedgerGitError(f"unable to execute git: {exc}") from exc
    if result.returncode not in allowed_returncodes:
        detail = result.stderr.strip() or result.stdout.strip() or "git failed"
        raise ReviewLedgerGitError(f"{' '.join(command)}: {detail}")
    return result.stdout


def find_repository_root(start: Path) -> Path:
    """Return the containing Git worktree root."""
    candidate = start if start.is_dir() else start.parent
    output = _git(candidate, ["rev-parse", "--show-toplevel"]).strip()
    if not output:
        raise ReviewLedgerGitError(f"no Git repository found from {start}")
    return Path(output).resolve()


def _changed_lines(text: str) -> tuple[str, ...]:
    return tuple(line for line in text.splitlines() if line.strip())


def capture_revision(
    repository: Path,
    revision: str,
    *,
    base_revision: str | None = None,
) -> ChangeCapture:
    """Capture a revision diff, defaulting to its first parent as the base."""
    root = find_repository_root(repository)
    full = _git(root, ["rev-parse", "--verify", f"{revision}^{{commit}}"]).strip()
    info = _git(
        root,
        ["show", "-s", "--format=%H%n%P%n%an%n%aI%n%s", full],
    ).splitlines()
    if len(info) < 5:
        raise ReviewLedgerGitError(f"unable to read commit metadata for {revision}")
    parents = info[1].split()
    if base_revision is not None:
        base = _git(
            root, ["rev-parse", "--verify", f"{base_revision}^{{commit}}"]
        ).strip()
    else:
        base = parents[0] if parents else None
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
        names = _git(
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
    else:
        patch = _git(
            root,
            [
                "diff",
                "--binary",
                "--find-renames",
                "--find-copies",
                base,
                full,
                "--",
            ],
        )
        names = _git(
            root,
            ["diff", "--name-status", "--find-renames", base, full, "--"],
        )
    return ChangeCapture(
        kind="revision",
        repository_root=root,
        target=full,
        base=base,
        head=full,
        patch=patch,
        status=names,
        changed_files=_changed_lines(names),
        author=info[2],
        authored_at=info[3],
        subject=info[4],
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
        raise ReviewLedgerGitError(
            f"unable to read untracked file {relative}: {exc}"
        ) from exc


def _worktree_pathspecs(root: Path, exclude_paths: Iterable[Path]) -> list[str]:
    excludes = {".ledger/ledger.toml", ".ledger/reviewledger/**"}
    for path in exclude_paths:
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(root).as_posix()
        except ValueError:
            continue
        excludes.add(f"{relative}/**" if resolved.is_dir() else relative)
    return [".", *(f":(exclude){item}" for item in sorted(excludes))]


def capture_worktree(
    repository: Path,
    *,
    exclude_paths: Iterable[Path] = (),
) -> ChangeCapture:
    """Capture staged, unstaged, and untracked changes relative to HEAD.

    Tool-owned reviewledger files are excluded to prevent a review snapshot from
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
        changed_files=_changed_lines(status),
        untracked_files=untracked,
    )
