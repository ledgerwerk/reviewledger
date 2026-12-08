"""Ledger-family project registration and storage resolution."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

from ledgercore import (
    ResolvedLedgerLayout,
    StorageKind,
    atomic_write_text,
    load_ledger_project,
    resolve_ledger_layout,
    validate_ledger_layout_storage,
    write_ledger_manifest,
)
from ledgercore.manifest import (
    LedgerProjectManifest,
    LedgerRegistration,
    MountDefinition,
)
from ledgercore.storage_binding import (
    initialize_config_binding,
    initialize_storage_binding,
    validate_storage_binding,
)

from reviewledger.errors import ReviewLedgerConfigError
from reviewledger.git import find_repository_root

TOOL_NAME = "reviewledger"
LEDGER_CODE = "rv"
DATA_MOUNT = "data"


@dataclass(frozen=True)
class ProjectPaths:
    """Resolved reviewledger paths for one source repository."""

    project_root: Path
    manifest_path: Path
    config_path: Path
    config_root: Path
    data_path: Path
    project_uuid: str


def _project_root(start: Path) -> Path:
    try:
        return find_repository_root(start)
    except Exception:
        candidate = start if start.is_dir() else start.parent
        return candidate.resolve()


def _validate_registration(manifest: LedgerProjectManifest) -> None:
    existing = manifest.ledgers.get(TOOL_NAME)
    if existing is None:
        return
    if set(existing.mounts) != {DATA_MOUNT}:
        raise ReviewLedgerConfigError(
            "reviewledger registration must contain exactly one mount named 'data'"
        )
    if existing.mounts[DATA_MOUNT].storage != "project":
        raise ReviewLedgerConfigError(
            "reviewledger data mount must use project storage"
        )


def _new_manifest(
    root: Path,
    *,
    project_name: str | None,
) -> LedgerProjectManifest:
    return LedgerProjectManifest(
        schema_version=3,
        project_uuid=str(uuid.uuid4()),
        project_name=project_name or root.name,
        ledgers={
            TOOL_NAME: LedgerRegistration(
                name=TOOL_NAME,
                mounts={
                    DATA_MOUNT: MountDefinition(name=DATA_MOUNT, storage="project")
                },
            )
        },
    )


def _with_registration(manifest: LedgerProjectManifest) -> LedgerProjectManifest:
    _validate_registration(manifest)
    if TOOL_NAME in manifest.ledgers:
        return manifest
    ledgers = dict(manifest.ledgers)
    ledgers[TOOL_NAME] = LedgerRegistration(
        name=TOOL_NAME,
        mounts={DATA_MOUNT: MountDefinition(name=DATA_MOUNT, storage="project")},
    )
    return LedgerProjectManifest(
        schema_version=manifest.schema_version,
        project_uuid=manifest.project_uuid,
        project_name=manifest.project_name,
        ledgers=ledgers,
    )


def _require_project_storage(storage: StorageKind) -> None:
    if storage != "project":
        raise ReviewLedgerConfigError(
            "reviewledger data mount must use project storage; "
            "local overrides are unsupported"
        )


def _validate_layout_storage(layout: ResolvedLedgerLayout) -> None:
    report = validate_ledger_layout_storage(layout)
    failures = [result for result in report.results if not result.valid]
    if failures:
        details = "; ".join(
            f"{result.path}: {result.reason or 'invalid storage binding'}"
            for result in failures
        )
        raise ReviewLedgerConfigError(
            f"reviewledger storage binding validation failed: {details}"
        )


def _tool_config_path(layout: ResolvedLedgerLayout) -> Path:
    if layout.tool_config_path is None:
        raise ReviewLedgerConfigError("reviewledger tool configuration path is missing")
    return layout.tool_config_path


def initialize_project(
    start: Path,
    *,
    project_name: str | None = None,
) -> ProjectPaths:
    """Register reviewledger and initialize its project-local storage."""
    root = _project_root(start)
    manifest_path = root / ".ledger" / "ledger.toml"
    if manifest_path.is_file():
        loaded = load_ledger_project(root)
        manifest = _with_registration(loaded.manifest)
    else:
        manifest = _new_manifest(root, project_name=project_name)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    write_ledger_manifest(manifest_path, manifest)

    loaded = load_ledger_project(root)
    layout = resolve_ledger_layout(
        loaded.locator,
        loaded.manifest,
        TOOL_NAME,
        local_overrides=loaded.local_overrides,
    )
    _require_project_storage(
        loaded.effective_ledgers[TOOL_NAME].mounts[DATA_MOUNT].storage
    )
    _validate_layout_storage(layout)
    initialize_config_binding(layout)
    config_path = _tool_config_path(layout)
    mount = layout.mounts[DATA_MOUNT]
    mount_validation = validate_storage_binding(mount, allow_missing=True)
    if not mount_validation.valid:
        raise ReviewLedgerConfigError(
            f"reviewledger data storage is invalid: {mount_validation.reason}"
        )
    if mount_validation.binding is None:
        initialize_storage_binding(mount)
    config_text = (
        "# Project-local reviewledger configuration.\n"
        "config_version = 1\n\n"
        "[ledger]\n"
        f'code = "{LEDGER_CODE}"\n'
        f'name = "{TOOL_NAME}"\n'
    )
    if not config_path.exists():
        atomic_write_text(config_path, config_text)
    return ProjectPaths(
        project_root=root,
        manifest_path=manifest_path,
        config_path=config_path,
        config_root=config_path.parent,
        data_path=mount.path,
        project_uuid=layout.project_uuid,
    )


def load_project_paths(start: Path) -> ProjectPaths:
    """Resolve an initialized reviewledger project without writing."""
    root = _project_root(start)
    try:
        loaded = load_ledger_project(root)
        _validate_registration(loaded.manifest)
        layout = resolve_ledger_layout(
            loaded.locator,
            loaded.manifest,
            TOOL_NAME,
            local_overrides=loaded.local_overrides,
        )
    except Exception as exc:
        raise ReviewLedgerConfigError(
            "reviewledger is not registered; run 'reviewledger init'"
        ) from exc
    _require_project_storage(
        loaded.effective_ledgers[TOOL_NAME].mounts[DATA_MOUNT].storage
    )
    _validate_layout_storage(layout)
    config_path = _tool_config_path(layout)
    mount = layout.mounts[DATA_MOUNT]
    result = validate_storage_binding(mount)
    if not result.valid:
        raise ReviewLedgerConfigError(
            f"reviewledger storage is not initialized: {result.reason}"
        )
    return ProjectPaths(
        project_root=root,
        manifest_path=loaded.locator.manifest_path,
        config_path=config_path,
        config_root=config_path.parent,
        data_path=mount.path,
        project_uuid=layout.project_uuid,
    )
