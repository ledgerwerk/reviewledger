"""Persistent records for inputs, changes, contexts, and review versions."""

from __future__ import annotations

import hashlib
import os
import tempfile
from collections.abc import Iterable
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

from reviewledger.baseline import validate_baseline
from reviewledger.errors import ReviewLedgerStorageError
from reviewledger.models import ChangeCapture, Verdict

LEDGER_CODE = "rv"


def _ref(local_id: str) -> str:
    return f"{LEDGER_CODE}:{local_id}"


def _local_id(value: str, expected_kind: str) -> str:
    token = value.strip().lower()
    if token.startswith(f"{LEDGER_CODE}:"):
        token = token.split(":", 1)[1]
    if not token.startswith(f"{expected_kind}-"):
        raise ReviewLedgerStorageError(
            f"expected {expected_kind} reference, got {value!r}"
        )
    return token


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
        raise ReviewLedgerStorageError(f"unable to write {path}: {exc}") from exc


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
            raise ReviewLedgerStorageError(
                f"unable to allocate {kind} record: {exc}"
            ) from exc
        return local_id, path
    raise ReviewLedgerStorageError(f"unable to allocate {kind} record")


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return cast(dict[str, Any], load_json_object(path))
    except Exception as exc:
        raise ReviewLedgerStorageError(f"unable to read {path}: {exc}") from exc


class ArtifactStore:
    """File-backed reviewledger data store rooted at one resolved mount."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._initialize_store_marker()
        self.inputs = self.root / "inputs"
        self.changes = self.root / "changes"
        self.contexts = self.root / "contexts"
        self.reviews = self.root / "reviews"
        self.baselines = self.root / "baselines"

    def _initialize_store_marker(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ReviewLedgerStorageError(
                f"unable to create reviewledger data directory {self.root}: {exc}"
            ) from exc
        store_path = self.root / "store.json"
        if store_path.is_file():
            marker = _read_json(store_path)
            if (
                marker.get("schema_version") != 2
                or marker.get("tool") != "reviewledger"
            ):
                raise ReviewLedgerStorageError(
                    f"unsupported reviewledger store marker {store_path}; "
                    "expected schema_version=2 and tool='reviewledger'"
                )
            return
        existing = [
            entry
            for entry in self.root.iterdir()
            if entry.name != ".ledger-project.toml"
        ]
        if existing:
            raise ReviewLedgerStorageError(
                f"reviewledger data at {self.root} has no schema-2 store marker; "
                "no migration is available, so recreate this development store"
            )
        write_json(store_path, {"schema_version": 2, "tool": "reviewledger"})

    def _record_dir(self, area: Path, value: str, kind: str) -> Path:
        local_id = _local_id(value, kind)
        path = area / local_id
        if not path.is_dir():
            raise ReviewLedgerStorageError(f"unknown {kind} record: {value}")
        return path

    def ingest_bytes(
        self,
        *,
        role: str,
        content: bytes,
        source: str | None = None,
        filename: str | None = None,
    ) -> str:
        local_id, directory = _claim_directory(self.inputs, "input")
        safe_name = Path(filename or "content.bin").name or "content.bin"
        content_path = directory / safe_name
        _atomic_write_bytes(content_path, content)
        metadata = {
            "schema_version": 1,
            "id": local_id,
            "ref": _ref(local_id),
            "created_at": utc_now_iso(),
            "role": role,
            "source": source,
            "filename": safe_name,
            "sha256": _sha256(content),
            "size_bytes": len(content),
        }
        write_json(directory / "metadata.json", metadata)
        return _ref(local_id)

    def ingest_text(
        self,
        *,
        role: str,
        text: str,
        source: str | None = None,
        filename: str = "content.txt",
    ) -> str:
        return self.ingest_bytes(
            role=role,
            content=text.encode("utf-8"),
            source=source,
            filename=filename,
        )

    def ingest_file(self, path: Path, *, role: str, source: str | None = None) -> str:
        try:
            content = path.read_bytes()
        except OSError as exc:
            raise ReviewLedgerStorageError(f"unable to ingest {path}: {exc}") from exc
        return self.ingest_bytes(
            role=role,
            content=content,
            source=source or str(path),
            filename=path.name,
        )

    def _baseline_index_path(self) -> Path:
        return self.baselines / "index.json"

    def _baseline_index(self) -> dict[str, Any]:
        path = self._baseline_index_path()
        if not path.is_file():
            return {"schema_version": 1, "active_ref": None, "records": []}
        index = _read_json(path)
        if index.get("schema_version") != 1 or not isinstance(
            index.get("records"), list
        ):
            raise ReviewLedgerStorageError(f"invalid baseline index {path}")
        return index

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
        errors = validate_baseline(body)
        if errors:
            raise ReviewLedgerStorageError(
                "invalid baseline body: " + "; ".join(errors)
            )
        supersedes_ref = None
        if supersedes is not None:
            supersedes_ref = _ref(_local_id(supersedes, "baseline"))
            self.baseline(supersedes_ref)

        request_ref = self.ingest_text(
            role="baseline-request",
            text=request,
            source="user-request",
            filename="request.txt",
        )
        root = repository_root.resolve()
        source_refs: list[str] = []
        for path in source_files:
            resolved = path.resolve()
            try:
                source = resolved.relative_to(root).as_posix()
            except ValueError:
                source = str(resolved)
            source_refs.append(
                self.ingest_file(path, role="baseline-source", source=source)
            )

        local_id, directory = _claim_directory(self.baselines, "baseline")
        reference = _ref(local_id)
        created_at = utc_now_iso()
        metadata = {
            "schema_version": 1,
            "id": local_id,
            "ref": reference,
            "created_at": created_at,
            "request_ref": request_ref,
            "source_refs": source_refs,
            "repository_head": repository_head,
            "supersedes": supersedes_ref,
            "body_sha256": _sha256(body.encode("utf-8")),
        }
        atomic_write_text(directory / "baseline.md", body)
        write_json(directory / "metadata.json", metadata)

        index = self._baseline_index()
        record: dict[str, Any] = {
            "ref": reference,
            "created_at": created_at,
            "path": f"{local_id}/baseline.md",
        }
        if supersedes_ref is not None:
            record["supersedes"] = supersedes_ref
        index["records"].append(record)
        if activate:
            index["active_ref"] = reference
        write_json(self._baseline_index_path(), index)
        return reference

    def baseline(self, value: str) -> dict[str, Any]:
        directory = self._record_dir(self.baselines, value, "baseline")
        metadata = _read_json(directory / "metadata.json")
        body_path = directory / "baseline.md"
        try:
            body_hash = _sha256(body_path.read_bytes())
        except OSError as exc:
            raise ReviewLedgerStorageError(
                f"unable to read baseline document {body_path}: {exc}"
            ) from exc
        if body_hash != metadata.get("body_sha256"):
            raise ReviewLedgerStorageError(
                f"baseline document hash does not match metadata: {body_path}"
            )
        return metadata

    def baseline_bundle(self, value: str) -> dict[str, Any]:
        metadata = self.baseline(value)
        directory = self._record_dir(self.baselines, value, "baseline")
        source_refs = [str(ref) for ref in metadata.get("source_refs", [])]
        return {
            "metadata": metadata,
            "path": str(directory / "baseline.md"),
            "metadata_path": str(directory / "metadata.json"),
            "sources": [str(self.input_content_path(ref)) for ref in source_refs],
        }

    def active_baseline_ref(self) -> str | None:
        return self._baseline_index().get("active_ref")

    def list_baselines(self) -> list[dict[str, Any]]:
        return list(self._baseline_index()["records"])

    def activate_baseline(self, value: str) -> dict[str, Any]:
        metadata = self.baseline(value)
        index = self._baseline_index()
        index["active_ref"] = metadata["ref"]
        write_json(self._baseline_index_path(), index)
        return index

    def store_change(self, capture: ChangeCapture) -> str:
        local_id, directory = _claim_directory(self.changes, "change")
        (directory / "untracked").mkdir()
        atomic_write_text(directory / "patch.diff", capture.patch)
        atomic_write_text(directory / "status.txt", capture.status)
        atomic_write_text(directory / "stat.txt", capture.stat)
        atomic_write_text(directory / "commits.txt", capture.commits)
        untracked_metadata: list[dict[str, Any]] = []
        for item in capture.untracked_files:
            try:
                relative = validate_relative_posix_path(item.relative_path)
            except Exception as exc:
                raise ReviewLedgerStorageError(
                    f"unsafe untracked path {item.relative_path!r}: {exc}"
                ) from exc
            target = directory / "untracked" / relative
            _atomic_write_bytes(target, item.content)
            untracked_metadata.append(
                {
                    "path": relative,
                    "sha256": _sha256(item.content),
                    "size_bytes": len(item.content),
                    "is_symlink": item.is_symlink,
                }
            )
        metadata = {
            "schema_version": 2,
            "id": local_id,
            "ref": _ref(local_id),
            "created_at": utc_now_iso(),
            "kind": capture.kind,
            "selector": capture.target,
            "base_ref": capture.base_ref,
            "head_ref": capture.head_ref,
            "base": capture.base,
            "head": capture.head,
            "merge_base": capture.merge_base,
            "captured_head": capture.captured_head,
            "repository_name": capture.repository_root.name,
            "author": capture.author,
            "authored_at": capture.authored_at,
            "subject": capture.subject,
            "patch_sha256": _sha256(capture.patch.encode("utf-8")),
            "changed_files": list(capture.changed_files),
            "untracked_files": untracked_metadata,
        }
        write_json(directory / "metadata.json", metadata)
        return _ref(local_id)

    def _context_baseline_ref(self, value: str | None) -> str:
        baseline_ref = value if value is not None else self.active_baseline_ref()
        if baseline_ref is None:
            raise ReviewLedgerStorageError(
                "no active baseline exists; activate a baseline "
                "or pass an explicit baseline"
            )
        canonical_ref = _ref(_local_id(baseline_ref, "baseline"))
        self.baseline(canonical_ref)
        return canonical_ref

    def create_context(
        self,
        *,
        change_ref: str,
        request: str,
        reference_files: Iterable[Path] = (),
        repository_root: Path | None = None,
        baseline_ref: str | None = None,
        based_on_review: str | None = None,
    ) -> str:
        selected_baseline = self._context_baseline_ref(baseline_ref)
        self._record_dir(self.changes, change_ref, "change")
        request_ref = self.ingest_text(
            role="request",
            text=request,
            source="user-request",
            filename="request.txt",
        )
        reference_refs: list[str] = []
        for path in reference_files:
            source = str(path)
            if repository_root is not None:
                try:
                    source = (
                        path.resolve().relative_to(repository_root.resolve()).as_posix()
                    )
                except ValueError:
                    source = str(path.resolve())
            reference_refs.append(
                self.ingest_file(path, role="reference", source=source)
            )
        local_id, directory = _claim_directory(self.contexts, "context")
        change_meta = self.change_metadata(change_ref)
        document = {
            "schema_version": 2,
            "id": local_id,
            "ref": _ref(local_id),
            "created_at": utc_now_iso(),
            "change_ref": change_ref,
            "baseline_ref": selected_baseline,
            "target": {
                "kind": change_meta["kind"],
                "selector": change_meta["selector"],
                "base_ref": change_meta.get("base_ref"),
                "head_ref": change_meta.get("head_ref"),
                "base": change_meta.get("base"),
                "head": change_meta.get("head"),
                "merge_base": change_meta.get("merge_base"),
                "captured_head": change_meta.get("captured_head"),
            },
            "request_ref": request_ref,
            "reference_refs": reference_refs,
            "based_on_review": based_on_review,
        }
        write_json(directory / "context.json", document)
        return _ref(local_id)

    def create_context_from_capture(
        self,
        *,
        capture: ChangeCapture,
        request: str,
        reference_files: Iterable[Path] = (),
        baseline_ref: str | None = None,
        based_on_review: str | None = None,
    ) -> str:
        selected_baseline = self._context_baseline_ref(baseline_ref)
        change_ref = self.store_change(capture)
        return self.create_context(
            change_ref=change_ref,
            request=request,
            reference_files=reference_files,
            repository_root=capture.repository_root,
            baseline_ref=selected_baseline,
            based_on_review=based_on_review,
        )

    def input_metadata(self, value: str) -> dict[str, Any]:
        directory = self._record_dir(self.inputs, value, "input")
        return _read_json(directory / "metadata.json")

    def input_content_path(self, value: str) -> Path:
        directory = self._record_dir(self.inputs, value, "input")
        metadata = _read_json(directory / "metadata.json")
        filename = str(metadata.get("filename") or "content.bin")
        return directory / Path(filename).name

    def change_metadata(self, value: str) -> dict[str, Any]:
        directory = self._record_dir(self.changes, value, "change")
        return _read_json(directory / "metadata.json")

    def context(self, value: str) -> dict[str, Any]:
        directory = self._record_dir(self.contexts, value, "context")
        return _read_json(directory / "context.json")

    def context_bundle(self, value: str) -> dict[str, Any]:
        context = self.context(value)
        change_dir = self._record_dir(
            self.changes, str(context["change_ref"]), "change"
        )
        baseline = self.baseline_bundle(str(context["baseline_ref"]))
        request_ref = str(context["request_ref"])
        references = [str(item) for item in context.get("reference_refs", [])]
        return {
            "context": context,
            "context_ref": context["ref"],
            "baseline_ref": context["baseline_ref"],
            "change_ref": context["change_ref"],
            "target": context["target"],
            "paths": {
                "baseline": baseline["path"],
                "baseline_metadata": baseline["metadata_path"],
                "change_metadata": str(change_dir / "metadata.json"),
                "patch": str(change_dir / "patch.diff"),
                "status": str(change_dir / "status.txt"),
                "stat": str(change_dir / "stat.txt"),
                "commits": str(change_dir / "commits.txt"),
                "untracked": str(change_dir / "untracked"),
                "request": str(self.input_content_path(request_ref)),
                "references": [
                    str(self.input_content_path(item)) for item in references
                ],
            },
        }

    def _review_directory(self, value: str) -> Path:
        return self._record_dir(self.reviews, value, "review")

    def _new_review_directory(self) -> tuple[str, Path]:
        return _claim_directory(self.reviews, "review")

    @staticmethod
    def _version_path(directory: Path, review_id: str, version: int) -> Path:
        return directory / f"{review_id}-v{version:04d}.md"

    def _read_index(self, directory: Path) -> dict[str, Any]:
        return _read_json(directory / "index.json")

    def create_review(
        self,
        *,
        context_ref: str,
        verdict: Verdict,
        body: str,
        title: str | None = None,
        review_ref: str | None = None,
    ) -> tuple[str, int, Path]:
        context = self.context(context_ref)
        if review_ref is None:
            review_id, directory = self._new_review_directory()
            version = 1
            versions: list[dict[str, Any]] = []
        else:
            review_id = _local_id(review_ref, "review")
            directory = self._review_directory(review_id)
            index = self._read_index(directory)
            version = int(index.get("latest_version", 0)) + 1
            versions = list(index.get("versions", []))

        created_at = utc_now_iso()
        previous_ref = None if version == 1 else f"{_ref(review_id)}@v{version - 1}"
        metadata: dict[str, object] = {
            "schema_version": 2,
            "id": review_id,
            "ref": _ref(review_id),
            "version": version,
            "created_at": created_at,
            "title": title or f"Review {review_id} version {version}",
            "verdict": verdict,
            "context_ref": context_ref,
            "change_ref": context["change_ref"],
            "baseline_ref": context["baseline_ref"],
            "request_ref": context["request_ref"],
            "reference_refs": context.get("reference_refs", []),
            "supersedes": previous_ref,
        }
        rendered_body = body
        text = render_front_matter_text(
            metadata,
            rendered_body,
            key_order=(
                "schema_version",
                "id",
                "ref",
                "version",
                "created_at",
                "title",
                "verdict",
                "context_ref",
                "change_ref",
                "baseline_ref",
                "request_ref",
                "reference_refs",
                "supersedes",
            ),
            body_mode="ensure-single-final-newline",
        )
        path = self._version_path(directory, review_id, version)
        try:
            atomic_create_text(path, text)
        except Exception as exc:
            raise ReviewLedgerStorageError(
                f"unable to create review version {path}: {exc}"
            ) from exc
        versions.append(
            {
                "version": version,
                "created_at": created_at,
                "verdict": verdict,
                "context_ref": context_ref,
                "baseline_ref": context["baseline_ref"],
                "path": path.name,
            }
        )
        index_doc = {
            "schema_version": 2,
            "id": review_id,
            "ref": _ref(review_id),
            "latest_version": version,
            "versions": versions,
        }
        write_json(directory / "index.json", index_doc)
        return _ref(review_id), version, path

    def review_version(
        self, value: str, version: int | None = None
    ) -> tuple[dict[str, object], str, Path]:
        review_id = _local_id(value, "review")
        directory = self._review_directory(review_id)
        index = self._read_index(directory)
        selected = int(index["latest_version"]) if version is None else version
        path = self._version_path(directory, review_id, selected)
        if not path.is_file():
            raise ReviewLedgerStorageError(
                f"review {review_id} has no version {selected}"
            )
        metadata, body = read_front_matter_document(path)
        return metadata, body, path

    def latest_review_context(self, value: str) -> tuple[str, int]:
        metadata, _body, _path = self.review_version(value)
        return str(metadata["context_ref"]), cast(int, metadata["version"])

    def list_reviews(self) -> list[dict[str, Any]]:
        if not self.reviews.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for directory in sorted(self.reviews.glob("review-*")):
            index_path = directory / "index.json"
            if index_path.is_file():
                records.append(_read_json(index_path))
        return records
