"""Ledger-family project registration and storage resolution."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from ledgercore import (
    StorageKind,
    atomic_write_text,
    load_ledger_project,
    resolve_ledger_layout,
    set_local_mount_override,
    validate_ledger_layout_storage,
    write_ledger_local_config,
    write_ledger_manifest,
)
from ledgercore.manifest import (
    EffectiveLedgerRegistration,
    LedgerProjectManifest,
    LedgerRegistration,
    MountDefinition,
)
from ledgercore.storage_binding import (
    initialize_config_binding,
    initialize_external_store,
    initialize_storage_binding,
    validate_storage_binding,
)

from verdictledger.errors import VerdictLedgerConfigError
from verdictledger.git import find_repository_root

TOOL_NAME = "verdictledger"
LEDGER_CODE = "vl"
DATA_MOUNT = "data"
CACHE_MOUNT = "cache"
DEFAULT_DATA_STORAGE: StorageKind = "external"
DEFAULT_EXTERNAL_ROOT = "../ledger"


@dataclass(frozen=True)
class ProjectPaths:
    """Resolved verdictledger paths for one source repository."""

    project_root: Path
    manifest_path: Path
    config_path: Path
    config_root: Path
    data_path: Path
    cache_path: Path
    project_uuid: str


def _project_root(start: Path) -> Path:
    try:
        return find_repository_root(start)
    except Exception:  # noqa: BLE001
        candidate = start if start.is_dir() else start.parent
        return candidate.resolve()


def _registration(data_storage: StorageKind, external_root: str) -> LedgerRegistration:
    if data_storage not in {"project", "external", "user-data"}:
        raise VerdictLedgerConfigError(
            f"unsupported verdictledger data storage {data_storage!r}"
        )
    return LedgerRegistration(
        name=TOOL_NAME,
        mounts={
            DATA_MOUNT: MountDefinition(
                name=DATA_MOUNT,
                storage=data_storage,
                external_root=external_root if data_storage == "external" else None,
            ),
            CACHE_MOUNT: MountDefinition(name=CACHE_MOUNT, storage="cache"),
        },
    )


def _validate_registration(
    registration: LedgerRegistration | EffectiveLedgerRegistration,
) -> None:
    mounts = registration.mounts
    if set(mounts) != {DATA_MOUNT, CACHE_MOUNT}:
        raise VerdictLedgerConfigError(
            "verdictledger registration must contain 'data' and 'cache' mounts"
        )
    if mounts[DATA_MOUNT].storage not in {"project", "external", "user-data"}:
        raise VerdictLedgerConfigError(
            "verdictledger data mount must use project, external, or user-data storage"
        )
    if mounts[CACHE_MOUNT].storage != "cache":
        raise VerdictLedgerConfigError(
            "verdictledger cache mount must use cache storage"
        )


def _new_manifest(
    root: Path,
    *,
    project_name: str | None,
    data_storage: StorageKind,
    external_root: str,
) -> LedgerProjectManifest:
    return LedgerProjectManifest(
        schema_version=3,
        project_uuid=str(uuid.uuid4()),
        project_name=project_name or root.name,
        ledgers={
            TOOL_NAME: _registration(data_storage, external_root),
        },
    )


def _with_registration(
    manifest: LedgerProjectManifest,
    *,
    data_storage: StorageKind,
    external_root: str,
) -> LedgerProjectManifest:
    ledgers = dict(manifest.ledgers)
    ledgers[TOOL_NAME] = _registration(data_storage, external_root)
    return LedgerProjectManifest(
        schema_version=manifest.schema_version,
        project_uuid=manifest.project_uuid,
        project_name=manifest.project_name,
        ledgers=ledgers,
    )


def _validate_layout_storage(layout: Any) -> None:
    report = validate_ledger_layout_storage(layout)
    failures = [result for result in report.results if not result.valid]
    if failures:
        details = "; ".join(
            f"{result.path}: {result.reason or 'invalid storage binding'}"
            for result in failures
        )
        raise VerdictLedgerConfigError(
            f"verdictledger storage binding validation failed: {details}"
        )


def _tool_config_path(layout: Any) -> Path:
    if layout.tool_config_path is None:
        raise VerdictLedgerConfigError(
            "verdictledger tool configuration path is missing"
        )
    return cast(Path, layout.tool_config_path)


def _initialize_external_mount(layout: Any) -> None:
    mount = layout.mounts[DATA_MOUNT]
    if mount.storage == "external" and mount.root is not None:
        initialize_external_store(mount.root)


def _initialize_data_binding(layout: Any) -> None:
    mount = layout.mounts[DATA_MOUNT]
    result = validate_storage_binding(mount, allow_missing=True)
    if not result.valid:
        raise VerdictLedgerConfigError(
            f"verdictledger data storage is invalid: {result.reason}"
        )
    if result.binding is None:
        initialize_storage_binding(mount)


def _initialize_cache_binding(layout: Any) -> None:
    mount = layout.mounts[CACHE_MOUNT]
    result = validate_storage_binding(mount, allow_missing=True)
    if not result.valid:
        raise VerdictLedgerConfigError(
            f"verdictledger cache storage is invalid: {result.reason}"
        )
    if result.binding is None:
        initialize_storage_binding(mount)


def initialize_project(
    start: Path,
    *,
    project_name: str | None = None,
    data_storage: StorageKind = DEFAULT_DATA_STORAGE,
    external_root: str = DEFAULT_EXTERNAL_ROOT,
    local_storage_override: bool = False,
) -> ProjectPaths:
    """Register verdictledger and initialize its resolved storage."""
    root = _project_root(start)
    manifest_path = root / ".ledger" / "ledger.toml"
    shared_storage: StorageKind = "external" if local_storage_override else data_storage
    shared_external_root = external_root or DEFAULT_EXTERNAL_ROOT
    if manifest_path.is_file():
        loaded = load_ledger_project(root)
        manifest = _with_registration(
            loaded.manifest,
            data_storage=shared_storage,
            external_root=shared_external_root,
        )
    else:
        manifest = _new_manifest(
            root,
            project_name=project_name,
            data_storage=shared_storage,
            external_root=shared_external_root,
        )
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    write_ledger_manifest(manifest_path, manifest)

    loaded = load_ledger_project(root)
    shared_layout = resolve_ledger_layout(loaded.locator, loaded.manifest, TOOL_NAME)
    initialize_config_binding(shared_layout)
    _initialize_external_mount(shared_layout)
    _initialize_data_binding(shared_layout)

    if local_storage_override:
        overrides = set_local_mount_override(
            loaded,
            TOOL_NAME,
            DATA_MOUNT,
            storage=data_storage,
            root=shared_external_root if data_storage == "external" else None,
        )
        write_ledger_local_config(loaded.locator.local_config_path, overrides)
        loaded = load_ledger_project(root)

    layout = resolve_ledger_layout(
        loaded.locator,
        loaded.manifest,
        TOOL_NAME,
        local_overrides=loaded.local_overrides,
    )
    _validate_registration(loaded.effective_ledgers[TOOL_NAME])
    initialize_config_binding(layout)
    _initialize_external_mount(layout)
    _initialize_data_binding(layout)
    _initialize_cache_binding(layout)
    _validate_layout_storage(layout)

    config_path = _tool_config_path(layout)
    config_text = (
        "# Project-local verdictledger configuration.\n"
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
        data_path=layout.mounts[DATA_MOUNT].path,
        cache_path=layout.mounts[CACHE_MOUNT].path,
        project_uuid=layout.project_uuid,
    )


def load_project_paths(start: Path) -> ProjectPaths:
    """Resolve an initialized verdictledger project without writing."""
    root = _project_root(start)
    try:
        loaded = load_ledger_project(root)
        layout = resolve_ledger_layout(
            loaded.locator,
            loaded.manifest,
            TOOL_NAME,
            local_overrides=loaded.local_overrides,
        )
    except Exception as exc:
        raise VerdictLedgerConfigError(
            "verdictledger is not registered; run 'verdictledger init'"
        ) from exc
    registration = loaded.effective_ledgers[TOOL_NAME]
    _validate_registration(registration)
    _validate_layout_storage(layout)
    config_path = _tool_config_path(layout)
    mount = layout.mounts[DATA_MOUNT]
    result = validate_storage_binding(mount)
    if not result.valid:
        raise VerdictLedgerConfigError(
            f"verdictledger storage is not initialized: {result.reason}"
        )
    return ProjectPaths(
        project_root=root,
        manifest_path=loaded.locator.manifest_path,
        config_path=config_path,
        config_root=config_path.parent,
        data_path=mount.path,
        cache_path=layout.mounts[CACHE_MOUNT].path,
        project_uuid=layout.project_uuid,
    )
