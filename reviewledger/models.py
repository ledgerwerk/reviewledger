"""Immutable values shared by Git capture and storage."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

TargetKind = Literal["revision", "range", "branch", "worktree"]
Verdict = Literal["accept", "request-changes", "blocked", "needs-review"]


@dataclass(frozen=True)
class CapturedFile:
    """One untracked file captured with a worktree snapshot."""

    relative_path: str
    content: bytes
    is_symlink: bool = False


@dataclass(frozen=True)
class ChangeCapture:
    """A reproducible description of one Git change target."""

    kind: TargetKind
    repository_root: Path
    target: str
    base: str | None
    head: str | None
    patch: str
    status: str
    changed_files: tuple[str, ...]
    untracked_files: tuple[CapturedFile, ...] = ()
    author: str | None = None
    authored_at: str | None = None
    subject: str | None = None
    base_ref: str | None = None
    head_ref: str | None = None
    merge_base: str | None = None
    captured_head: str | None = None
    stat: str = ""
    commits: str = ""
