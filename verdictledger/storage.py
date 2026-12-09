"""Persistent Verdictledger contexts, snapshots, baselines, and review versions."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

from ledgercore import (
    atomic_create_text,
    atomic_write_text,
    load_json_object,
    read_front_matter_document,
    render_front_matter_text,
    utc_now_iso,
    validate_relative_posix_path,
    write_json,
)

from verdictledger.assessments import (
    parse_review_assessment,
    serialize_review_assessment,
    validate_review_assessment,
)
from verdictledger.baseline import validate_baseline
from verdictledger.errors import VerdictLedgerError, VerdictLedgerStorageError
from verdictledger.git import git_blob_descriptor, read_git_blob, render_target_evidence
from verdictledger.goals import deserialize_goal_contract, serialize_goal_contract
from verdictledger.models import (
    ChangeCapture,
    GitTarget,
    GoalContract,
    ReviewAssessment,
    ReviewerMetadata,
    Verdict,
)

LEDGER_CODE = "vl"


def _ref(local_id: str) -> str:
    return f"{LEDGER_CODE}:{local_id}"


def _local_id(value: str, expected_kind: str) -> str:
    token = value.strip().lower()
    if token.startswith(f"{LEDGER_CODE}:"):
        token = token.split(":", 1)[1]
    if not token.startswith(f"{expected_kind}-"):
        raise VerdictLedgerStorageError(
            f"expected {expected_kind} reference, got {value!r}"
        )
    return token


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_markdown_body(body: str) -> str:
    normalized = body.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized:
        return ""
    return normalized.rstrip("\n") + "\n"


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except OSError as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise VerdictLedgerStorageError(f"unable to write {path}: {exc}") from exc


def _claim_directory(parent: Path, kind: str) -> tuple[str, Path]:
    parent.mkdir(parents=True, exist_ok=True)
    for number in range(1, 1_000_000):
        local_id = f"{kind}-{number:04d}"
        path = parent / local_id
        try:
            path.mkdir()
        except FileExistsError:
            continue
        except OSError as exc:
            raise VerdictLedgerStorageError(
                f"unable to allocate {kind} record: {exc}"
            ) from exc
        return local_id, path
    raise VerdictLedgerStorageError(f"unable to allocate {kind} record")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return cast(dict[str, Any], load_json_object(path))
    except Exception as exc:
        raise VerdictLedgerStorageError(f"unable to read {path}: {exc}") from exc


class ArtifactStore:
    """File-backed verdictledger data store rooted at one resolved mount."""

    def __init__(self, root: Path, *, cache_root: Path | None = None) -> None:
        self.root = root.resolve()
        self.cache_root = (
            cache_root.resolve()
            if cache_root is not None
            else Path(tempfile.gettempdir())
            / "verdictledger-cache"
            / _sha256(str(self.root).encode("utf-8"))
        )
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise VerdictLedgerStorageError(
                f"unable to create verdictledger data directory {self.root}: {exc}"
            ) from exc

        self.references = self.root / "references"

        self.contexts = self.root / "contexts"
        self.reviews = self.root / "reviews"
        self.baselines = self.root / "baselines"
        self.snapshots = self.root / "snapshots"

    def _record_dir(self, area: Path, value: str, kind: str) -> Path:
        local_id = _local_id(value, kind)
        path = area / local_id
        if not path.is_dir():
            raise VerdictLedgerStorageError(f"unknown {kind} record: {value}")
        return path

    def _baseline_state_path(self) -> Path:
        return self.baselines / "state.toml"

    def _baseline_state(self) -> dict[str, Any]:
        path = self._baseline_state_path()
        if not path.is_file():
            return {"schema_version": 1, "active_ref": None}
        try:
            from tomlkit import parse

            document = parse(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise VerdictLedgerStorageError(
                f"unable to read baseline state {path}: {exc}"
            ) from exc
        if document.get("schema_version") != 1:
            raise VerdictLedgerStorageError(f"invalid baseline state {path}")
        return {
            "schema_version": 1,
            "active_ref": document.get("active_baseline"),
        }

    def _write_baseline_state(self, active_ref: str) -> dict[str, Any]:
        from tomlkit import dumps, table

        document = table()
        document.add("schema_version", 1)
        document.add("active_baseline", active_ref)
        path = self._baseline_state_path()
        atomic_write_text(path, dumps(document))
        return {"schema_version": 1, "active_ref": active_ref}

    def _baseline_path(self, value: str) -> Path:
        local_id = _local_id(value, "baseline")
        return self.baselines / f"{local_id}.md"

    def create_baseline(
        self,
        *,
        request: str,
        source_files: Iterable[Path],
        body: str,
        repository_root: Path,
        repository_head: str,
        supersedes: str | None = None,
        activate: bool = True,
    ) -> str:
        canonical_body = _canonical_markdown_body(body)
        errors = validate_baseline(canonical_body)
        if errors:
            raise VerdictLedgerStorageError(
                "invalid baseline body: " + "; ".join(errors)
            )
        supersedes_ref = None
        if supersedes is not None:
            supersedes_ref = _ref(_local_id(supersedes, "baseline"))
            self.baseline(supersedes_ref)

        root = repository_root.resolve()
        source_descriptors: list[dict[str, Any]] = []
        for path in source_files:
            descriptor = self._reference_descriptor(path, root, repository_head)
            if descriptor["kind"] == "snapshot":
                current_target = git_blob_descriptor(path, "HEAD", repository=root)
                if current_target is not None:
                    raise VerdictLedgerStorageError(
                        f"tracked baseline source {path} is unavailable at "
                        f"source revision {repository_head}"
                    )
            source_descriptors.append(descriptor)
        self.baselines.mkdir(parents=True, exist_ok=True)
        existing_ids = [
            int(path.stem.removeprefix("baseline-"))
            for path in self.baselines.glob("baseline-*.md")
            if path.stem.removeprefix("baseline-").isdigit()
        ]
        local_id = f"baseline-{max(existing_ids, default=0) + 1:04d}"
        reference = _ref(local_id)
        created_at = utc_now_iso()
        metadata = {
            "schema_version": 2,
            "id": local_id,
            "ref": reference,
            "created_at": created_at,
            "source_revision": repository_head,
            "source_descriptors": source_descriptors,
            "learning_request": request,
            "supersedes": supersedes_ref,
            "body_sha256": _sha256(canonical_body.encode("utf-8")),
        }
        text = render_front_matter_text(
            metadata,
            canonical_body,
            key_order=(
                "schema_version",
                "id",
                "ref",
                "created_at",
                "source_revision",
                "source_descriptors",
                "learning_request",
                "supersedes",
                "body_sha256",
            ),
            body_mode="ensure-single-final-newline",
        )
        path = self._baseline_path(reference)
        try:
            atomic_create_text(path, text)
        except Exception as exc:
            raise VerdictLedgerStorageError(
                f"unable to create baseline document {path}: {exc}"
            ) from exc
        if activate:
            self._write_baseline_state(reference)
        return reference

    def baseline(self, value: str) -> dict[str, Any]:
        path = self._baseline_path(value)
        if not path.is_file():
            raise VerdictLedgerStorageError(f"unknown baseline record: {value}")
        try:
            metadata, body = read_front_matter_document(path)
        except Exception as exc:
            raise VerdictLedgerStorageError(
                f"unable to read baseline document {path}: {exc}"
            ) from exc
        if _sha256(body.encode("utf-8")) != metadata.get("body_sha256"):
            raise VerdictLedgerStorageError(
                f"baseline document hash does not match metadata: {path}"
            )
        return metadata

    def baseline_bundle(self, value: str) -> dict[str, Any]:
        metadata = self.baseline(value)
        path = self._baseline_path(value)
        return {
            "metadata": metadata,
            "path": str(path),
            "metadata_path": str(path),
            "sources": metadata.get("source_descriptors", []),
        }

    def active_baseline_ref(self) -> str | None:
        return cast(str | None, self._baseline_state()["active_ref"])

    def list_baselines(self) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for path in sorted(self.baselines.glob("baseline-*.md")):
            try:
                metadata, _body = read_front_matter_document(path)
            except Exception as exc:
                raise VerdictLedgerStorageError(
                    f"unable to read baseline document {path}: {exc}"
                ) from exc
            records.append(
                {
                    "ref": metadata["ref"],
                    "created_at": metadata["created_at"],
                    "path": path.name,
                    "supersedes": metadata.get("supersedes"),
                }
            )
        return records

    def activate_baseline(self, value: str) -> dict[str, Any]:
        metadata = self.baseline(value)
        return self._write_baseline_state(str(metadata["ref"]))

    def store_change(self, capture: ChangeCapture) -> tuple[GitTarget, str | None]:
        target = GitTarget.from_capture(capture)
        snapshot_ref: str | None = None
        if capture.kind == "worktree":
            snapshot_id, snapshot_dir = _claim_directory(self.snapshots, "worktree")
            untracked_dir = snapshot_dir / "untracked"
            untracked_dir.mkdir()
            files: list[dict[str, Any]] = []
            for item in capture.untracked_files:
                try:
                    relative = validate_relative_posix_path(item.relative_path)
                except Exception as exc:
                    raise VerdictLedgerStorageError(
                        f"unsafe untracked path {item.relative_path!r}: {exc}"
                    ) from exc
                _atomic_write_bytes(untracked_dir / relative, item.content)
                files.append(
                    {
                        "path": relative,
                        "sha256": _sha256(item.content),
                        "size_bytes": len(item.content),
                        "is_symlink": item.is_symlink,
                    }
                )
            atomic_write_text(snapshot_dir / "patch.diff", capture.patch)
            atomic_write_text(snapshot_dir / "status.txt", capture.status)
            atomic_write_text(snapshot_dir / "stat.txt", capture.stat)
            atomic_write_text(snapshot_dir / "commits.txt", capture.commits)
            snapshot_ref = _ref(snapshot_id)
            write_json(
                snapshot_dir / "metadata.json",
                {
                    "schema_version": 2,
                    "id": snapshot_id,
                    "ref": snapshot_ref,
                    "captured_head": target.captured_head or target.head,
                    "patch_sha256": _sha256(capture.patch.encode("utf-8")),
                    "status_sha256": _sha256(capture.status.encode("utf-8")),
                    "stat_sha256": _sha256(capture.stat.encode("utf-8")),
                    "commits_sha256": _sha256(capture.commits.encode("utf-8")),
                    "files": files,
                },
            )
        return target, snapshot_ref

    def _context_baseline_ref(self, value: str | None) -> str:
        baseline_ref = value if value is not None else self.active_baseline_ref()
        if baseline_ref is None:
            raise VerdictLedgerStorageError(
                "no active baseline exists; activate a baseline "
                "or pass an explicit baseline"
            )
        canonical_ref = _ref(_local_id(baseline_ref, "baseline"))
        self.baseline(canonical_ref)
        return canonical_ref

    def _reference_descriptor(
        self,
        path: Path,
        repository_root: Path,
        revision: str | None,
        *,
        worktree: bool = False,
    ) -> dict[str, Any]:
        descriptor = (
            git_blob_descriptor(path, revision, repository=repository_root)
            if revision is not None
            else None
        )
        content: bytes | None = None
        if descriptor is not None:
            if not worktree:
                return descriptor
            try:
                content = path.read_bytes()
            except OSError as exc:
                raise VerdictLedgerStorageError(
                    f"unable to read reference {path}: {exc}"
                ) from exc
            if content == read_git_blob(descriptor, repository=repository_root):
                return descriptor
        if content is None:
            try:
                content = path.read_bytes()
            except OSError as exc:
                raise VerdictLedgerStorageError(
                    f"unable to read reference {path}: {exc}"
                ) from exc
        reference_id, directory = _claim_directory(self.references, "reference")
        filename = Path(path.name).name or "reference.bin"
        content_path = directory / filename
        _atomic_write_bytes(content_path, content)
        try:
            source_path = (
                path.resolve().relative_to(repository_root.resolve()).as_posix()
            )
        except ValueError:
            source_path = str(path.resolve())
        return {
            "kind": "snapshot",
            "path": source_path,
            "snapshot_path": content_path.relative_to(self.root).as_posix(),
            "sha256": _sha256(content),
            "size_bytes": len(content),
            "ref": _ref(reference_id),
        }

    def create_context(
        self,
        *,
        target: GitTarget,
        request: str,
        goal: GoalContract,
        reference_files: Iterable[Path] = (),
        reference_descriptors: Iterable[dict[str, Any]] = (),
        repository_root: Path,
        worktree_snapshot_ref: str | None = None,
        baseline_ref: str | None = None,
        based_on_review: str | None = None,
    ) -> str:
        selected_baseline = self._context_baseline_ref(baseline_ref)
        root = repository_root.resolve()
        descriptors = list(reference_descriptors)
        descriptors.extend(
            self._reference_descriptor(
                path,
                root,
                target.head,
                worktree=target.kind == "worktree",
            )
            for path in reference_files
        )
        local_id, directory = _claim_directory(self.contexts, "context")
        document = {
            "schema_version": 5,
            "id": local_id,
            "ref": _ref(local_id),
            "created_at": utc_now_iso(),
            "baseline_ref": selected_baseline,
            "target": asdict(target),
            "goal": serialize_goal_contract(goal),
            "worktree_snapshot_ref": worktree_snapshot_ref,
            "repository_root": str(root),
            "review_focus": request,
            "reference_descriptors": descriptors,
            "based_on_review": based_on_review,
        }
        write_json(directory / "context.json", document)
        return _ref(local_id)

    def create_context_from_capture(
        self,
        *,
        capture: ChangeCapture,
        request: str,
        goal: GoalContract,
        reference_files: Iterable[Path] = (),
        reference_descriptors: Iterable[dict[str, Any]] = (),
        baseline_ref: str | None = None,
        based_on_review: str | None = None,
    ) -> str:
        selected_baseline = self._context_baseline_ref(baseline_ref)
        target, snapshot_ref = self.store_change(capture)
        return self.create_context(
            target=target,
            request=request,
            goal=goal,
            reference_files=reference_files,
            repository_root=capture.repository_root,
            worktree_snapshot_ref=snapshot_ref,
            reference_descriptors=reference_descriptors,
            baseline_ref=selected_baseline,
            based_on_review=based_on_review,
        )

    def context(self, value: str) -> dict[str, Any]:
        directory = self._record_dir(self.contexts, value, "context")
        return _read_json(directory / "context.json")

    def context_bundle(self, value: str) -> dict[str, Any]:
        context = self.context(value)
        context_path = (
            self._record_dir(self.contexts, value, "context") / "context.json"
        )
        target_data = cast(dict[str, Any], context["target"])
        target = GitTarget(**target_data)
        baseline = self.baseline_bundle(str(context["baseline_ref"]))
        repository_root = Path(str(context["repository_root"]))
        paths: dict[str, Any] = {
            "baseline": baseline["path"],
            "baseline_metadata": baseline["metadata_path"],
            "context": str(context_path),
        }

        snapshot_ref = context.get("worktree_snapshot_ref")
        if snapshot_ref is not None:
            snapshot_dir = self._record_dir(
                self.snapshots, str(snapshot_ref), "worktree"
            )
            snapshot_metadata = _read_json(snapshot_dir / "metadata.json")
            if snapshot_metadata.get("schema_version") != 2:
                raise VerdictLedgerStorageError(
                    "unsupported worktree snapshot metadata schema"
                )
            patch_path = snapshot_dir / "patch.diff"
            if _sha256(patch_path.read_bytes()) != snapshot_metadata.get(
                "patch_sha256"
            ):
                raise VerdictLedgerStorageError(
                    f"worktree patch hash mismatch: {patch_path}"
                )
            for name in ("status", "stat", "commits"):
                evidence_path = snapshot_dir / f"{name}.txt"
                if _sha256(evidence_path.read_bytes()) != snapshot_metadata.get(
                    f"{name}_sha256"
                ):
                    raise VerdictLedgerStorageError(
                        f"worktree {name} hash mismatch: {evidence_path}"
                    )
            for item in snapshot_metadata.get("files", []):
                file_path = snapshot_dir / "untracked" / str(item["path"])
                if _sha256(file_path.read_bytes()) != item.get("sha256"):
                    raise VerdictLedgerStorageError(
                        f"worktree snapshot file hash mismatch: {file_path}"
                    )
            paths.update(
                {
                    "patch": str(patch_path),
                    "status": str(snapshot_dir / "status.txt"),
                    "stat": str(snapshot_dir / "stat.txt"),
                    "commits": str(snapshot_dir / "commits.txt"),
                    "untracked": str(snapshot_dir / "untracked"),
                    "snapshot_metadata": str(snapshot_dir / "metadata.json"),
                }
            )
        else:
            evidence = render_target_evidence(repository_root, target)
            evidence_dir = self.cache_root / str(context["id"]) / "target"
            evidence_dir.mkdir(parents=True, exist_ok=True)
            for name, evidence_content in evidence.items():
                suffix = ".diff" if name == "patch" else ".txt"
                evidence_path = evidence_dir / f"{name}{suffix}"
                atomic_write_text(evidence_path, evidence_content)
                paths[name] = str(evidence_path)

        references: list[str] = []
        reference_dir = self.cache_root / str(context["id"]) / "references"
        for number, descriptor_value in enumerate(
            context.get("reference_descriptors", []), start=1
        ):
            descriptor = cast(dict[str, Any], descriptor_value)
            if descriptor.get("kind") == "git-blob":
                blob_descriptor = cast(dict[str, str], descriptor)
                reference_content = read_git_blob(
                    blob_descriptor, repository=repository_root
                )
            elif descriptor.get("kind") == "snapshot":
                snapshot_path = self.root / str(descriptor["snapshot_path"])
                reference_content = snapshot_path.read_bytes()
                if _sha256(reference_content) != descriptor.get("sha256"):
                    raise VerdictLedgerStorageError(
                        f"reference snapshot hash mismatch: {snapshot_path}"
                    )
            else:
                raise VerdictLedgerStorageError("unknown reference descriptor kind")
            reference_dir.mkdir(parents=True, exist_ok=True)
            filename = Path(str(descriptor.get("path") or "reference.bin")).name
            materialized = reference_dir / f"{number:04d}-{filename}"
            _atomic_write_bytes(materialized, reference_content)
            references.append(str(materialized))
        paths["references"] = references
        paths["reference_descriptors"] = context.get("reference_descriptors", [])
        return {
            "context": context,
            "context_ref": context["ref"],
            "baseline_ref": context["baseline_ref"],
            "target": context["target"],
            "goal": context["goal"],
            "target_base_revision": target.base or target.head,
            "worktree_snapshot_ref": context.get("worktree_snapshot_ref"),
            "review_focus": context["review_focus"],
            "reference_descriptors": context.get("reference_descriptors", []),
            "paths": paths,
        }

    def _review_directory(self, value: str) -> Path:
        return self._record_dir(self.reviews, value, "review")

    def _new_review_directory(self) -> tuple[str, Path]:
        return _claim_directory(self.reviews, "review")

    @staticmethod
    def _version_path(directory: Path, review_id: str, version: int) -> Path:
        return directory / f"{review_id}-v{version:04d}.md"

    def _review_versions(self, directory: Path, review_id: str) -> list[int]:
        versions: list[int] = []
        for path in directory.glob(f"{review_id}-v*.md"):
            try:
                versions.append(int(path.stem.rsplit("-v", maxsplit=1)[1]))
            except ValueError:
                continue
        return sorted(versions)

    def create_review(
        self,
        *,
        context_ref: str,
        verdict: Verdict,
        body: str,
        title: str | None = None,
        review_ref: str | None = None,
        reviewer: ReviewerMetadata | None = None,
        assessment: ReviewAssessment | None = None,
    ) -> tuple[str, int, Path]:
        context = self.context(context_ref)
        if assessment is not None:
            goal_value = context.get("goal")
            if not isinstance(goal_value, dict):
                raise VerdictLedgerError("review context goal must be an object")
            assessment = validate_review_assessment(
                assessment, deserialize_goal_contract(goal_value)
            )
        if review_ref is None:
            review_id, directory = self._new_review_directory()
            version = 1
        else:
            review_id = _local_id(review_ref, "review")
            directory = self._review_directory(review_id)
            versions = self._review_versions(directory, review_id)
            version = (versions[-1] if versions else 0) + 1

        created_at = utc_now_iso()
        previous_ref = None if version == 1 else f"{_ref(review_id)}@v{version - 1}"
        metadata: dict[str, object] = {
            "schema_version": 4,
            "id": review_id,
            "ref": _ref(review_id),
            "version": version,
            "created_at": created_at,
            "title": title or f"Review {review_id} version {version}",
            "verdict": verdict,
            "context_ref": context_ref,
            "baseline_ref": context["baseline_ref"],
            "baseline_sha256": self.baseline(str(context["baseline_ref"]))[
                "body_sha256"
            ],
            "target": context["target"],
            "reviewer": asdict(reviewer) if reviewer is not None else None,
            "goal": context.get("goal"),
            "review_focus": context["review_focus"],
            "reference_descriptors": context.get("reference_descriptors", []),
            "based_on_review": context.get("based_on_review"),
            "worktree_snapshot_ref": context.get("worktree_snapshot_ref"),
            "supersedes": previous_ref,
        }
        text = render_front_matter_text(
            metadata,
            body,
            key_order=(
                "schema_version",
                "id",
                "ref",
                "version",
                "created_at",
                "title",
                "verdict",
                "context_ref",
                "baseline_ref",
                "baseline_sha256",
                "reviewer",
                "target",
                "goal",
                "review_focus",
                "reference_descriptors",
                "based_on_review",
                "worktree_snapshot_ref",
                "supersedes",
            ),
            body_mode="ensure-single-final-newline",
        )
        path = self._version_path(directory, review_id, version)
        try:
            atomic_create_text(path, text)
        except Exception as exc:
            raise VerdictLedgerStorageError(
                f"unable to create review version {path}: {exc}"
            ) from exc
        if assessment is not None:
            sidecar_path = path.with_suffix(".json")
            sidecar = serialize_review_assessment(
                assessment,
                review_ref=_ref(review_id),
                version=version,
                verdict=verdict,
                context_ref=context_ref,
            )
            try:
                atomic_create_text(
                    sidecar_path,
                    json.dumps(sidecar, indent=2, sort_keys=True, ensure_ascii=False)
                    + "\n",
                )
            except Exception as exc:
                raise VerdictLedgerStorageError(
                    f"review version {path} was persisted but assessment sidecar "
                    f"{sidecar_path} could not be written: {exc}"
                ) from exc
        return _ref(review_id), version, path

    def review_version(
        self, value: str, version: int | None = None
    ) -> tuple[dict[str, object], str, Path]:
        review_id = _local_id(value, "review")
        directory = self._review_directory(review_id)
        versions = self._review_versions(directory, review_id)
        selected = (versions[-1] if versions else 0) if version is None else version
        path = self._version_path(directory, review_id, selected)
        if not path.is_file():
            raise VerdictLedgerStorageError(
                f"review {review_id} has no version {selected}"
            )
        metadata, body = read_front_matter_document(path)
        return metadata, body, path

    def review_assessment(
        self, value: str, version: int | None = None
    ) -> dict[str, Any] | None:
        metadata, _body, record_path = self.review_version(value, version)
        sidecar_path = record_path.with_suffix(".json")
        if not sidecar_path.is_file():
            return None
        try:
            document = json.loads(sidecar_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise VerdictLedgerStorageError(
                f"unable to read review assessment {sidecar_path}: {exc}"
            ) from exc
        if not isinstance(document, dict):
            raise VerdictLedgerStorageError(
                f"review assessment must be a JSON object: {sidecar_path}"
            )
        try:
            parse_review_assessment(document)
        except VerdictLedgerError as exc:
            raise VerdictLedgerStorageError(
                f"invalid review assessment {sidecar_path}: {exc}"
            ) from exc
        expected_identity = {
            "review_ref": metadata["ref"],
            "version": metadata["version"],
            "verdict": metadata["verdict"],
            "context_ref": metadata["context_ref"],
        }
        if any(
            document.get(key) != expected for key, expected in expected_identity.items()
        ):
            raise VerdictLedgerStorageError(
                "review assessment identity does not match canonical review: "
                f"{sidecar_path}"
            )
        return cast(dict[str, Any], document)

    def latest_review_context(self, value: str) -> tuple[str, int]:
        metadata, _body, _path = self.review_version(value)
        return str(metadata["context_ref"]), cast(int, metadata["version"])

    def list_reviews(self) -> list[dict[str, Any]]:
        if not self.reviews.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for directory in sorted(self.reviews.glob("review-*")):
            if not directory.is_dir():
                continue
            versions = self._review_versions(directory, directory.name)
            if not versions:
                continue
            metadata, _body, _path = self.review_version(_ref(directory.name))
            record = dict(metadata)
            record["latest_version"] = versions[-1]
            record["versions"] = versions
            records.append(record)
        return records
