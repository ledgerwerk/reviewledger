"""Persistent records for inputs, changes, contexts, and review versions."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Any, Iterable, cast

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
        self.inputs = self.root / "inputs"
        self.changes = self.root / "changes"
        self.contexts = self.root / "contexts"
        self.reviews = self.root / "reviews"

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

    def store_change(self, capture: ChangeCapture) -> str:
        local_id, directory = _claim_directory(self.changes, "change")
        atomic_write_text(directory / "patch.diff", capture.patch)
        atomic_write_text(directory / "status.txt", capture.status)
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
            "schema_version": 1,
            "id": local_id,
            "ref": _ref(local_id),
            "created_at": utc_now_iso(),
            "kind": capture.kind,
            "repository_name": capture.repository_root.name,
            "target": capture.target,
            "base": capture.base,
            "head": capture.head,
            "author": capture.author,
            "authored_at": capture.authored_at,
            "subject": capture.subject,
            "patch_sha256": _sha256(capture.patch.encode("utf-8")),
            "changed_files": list(capture.changed_files),
            "untracked_files": untracked_metadata,
        }
        write_json(directory / "metadata.json", metadata)
        return _ref(local_id)

    def create_context(
        self,
        *,
        change_ref: str,
        request: str,
        reference_files: Iterable[Path] = (),
        repository_root: Path | None = None,
        based_on_review: str | None = None,
    ) -> str:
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
                        path.resolve()
                        .relative_to(repository_root.resolve())
                        .as_posix()
                    )
                except ValueError:
                    source = str(path.resolve())
            reference_refs.append(
                self.ingest_file(path, role="reference", source=source)
            )
        local_id, directory = _claim_directory(self.contexts, "context")
        change_meta = self.change_metadata(change_ref)
        document = {
            "schema_version": 1,
            "id": local_id,
            "ref": _ref(local_id),
            "created_at": utc_now_iso(),
            "change_ref": change_ref,
            "target": {
                "kind": change_meta["kind"],
                "target": change_meta["target"],
                "base": change_meta.get("base"),
                "head": change_meta.get("head"),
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
        based_on_review: str | None = None,
    ) -> str:
        change_ref = self.store_change(capture)
        return self.create_context(
            change_ref=change_ref,
            request=request,
            reference_files=reference_files,
            repository_root=capture.repository_root,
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
        request_ref = str(context["request_ref"])
        references = [str(item) for item in context.get("reference_refs", [])]
        return {
            "context": context,
            "paths": {
                "change_metadata": str(change_dir / "metadata.json"),
                "patch": str(change_dir / "patch.diff"),
                "status": str(change_dir / "status.txt"),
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
            "schema_version": 1,
            "id": review_id,
            "ref": _ref(review_id),
            "version": version,
            "created_at": created_at,
            "title": title or f"Review {review_id} version {version}",
            "verdict": verdict,
            "context_ref": context_ref,
            "change_ref": context["change_ref"],
            "request_ref": context["request_ref"],
            "reference_refs": context.get("reference_refs", []),
            "supersedes": previous_ref,
        }
        heading = f"# {metadata['title']}\n\n"
        verdict_text = verdict.replace("-", " ").upper()
        rendered_body = f"{heading}## Verdict\n\n**{verdict_text}**\n\n{body.strip()}\n"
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
                "path": path.name,
            }
        )
        index_doc = {
            "schema_version": 1,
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
        return str(metadata["context_ref"]), int(metadata["version"])

    def list_reviews(self) -> list[dict[str, Any]]:
        if not self.reviews.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for directory in sorted(self.reviews.glob("review-*")):
            index_path = directory / "index.json"
            if index_path.is_file():
                records.append(_read_json(index_path))
        return records
