"""Ledger-family project registration and storage resolution."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from ledgercore import (
    atomic_write_text,
    initialize_config_binding,
    initialize_external_store,
    initialize_storage_binding,
    load_ledger_project,
    resolve_ledger_layout,
    validate_storage_binding,
    write_ledger_manifest,
)
from ledgercore.manifest import (
    LedgerProjectManifest,
    LedgerRegistration,
    MountDefinition,
)

from reviewledger.errors import ReviewLedgerConfigError
from reviewledger.git import find_repository_root

TOOL_NAME = "reviewledger"
LEDGER_CODE = "rv"
DATA_MOUNT = "data"
StorageChoice = Literal["project", "external", "user-data"]


@dataclass(frozen=True)
class ProjectPaths:
    """Resolved reviewledger paths for one source repository."""

    project_root: Path
    manifest_path: Path
    config_path: Path
    data_path: Path
    project_uuid: str


def _project_root(start: Path) -> Path:
    try:
        return find_repository_root(start)
    except Exception:
        candidate = start if start.is_dir() else start.parent
        return candidate.resolve()


def _new_manifest(
    root: Path,
    *,
    project_name: str | None,
    storage: StorageChoice,
    external_root: str | None,
) -> LedgerProjectManifest:
    mount = MountDefinition(
        name=DATA_MOUNT,
        storage=storage,
        external_root=external_root,
    )
    return LedgerProjectManifest(
        schema_version=3,
        project_uuid=str(uuid.uuid4()),
        project_name=project_name or root.name,
        ledgers={
            TOOL_NAME: LedgerRegistration(name=TOOL_NAME, mounts={DATA_MOUNT: mount})
        },
    )


def _with_registration(
    manifest: LedgerProjectManifest,
    *,
    storage: StorageChoice,
    external_root: str | None,
) -> LedgerProjectManifest:
    existing = manifest.ledgers.get(TOOL_NAME)
    if existing is not None:
        mount = existing.mounts.get(DATA_MOUNT)
        if mount is None:
            raise ReviewLedgerConfigError(
                "reviewledger registration exists without a data mount"
            )
        if len(existing.mounts) != 1:
            raise ReviewLedgerConfigError(
                "reviewledger MVP expects exactly one mount named 'data'"
            )
        return manifest
    ledgers = dict(manifest.ledgers)
    ledgers[TOOL_NAME] = LedgerRegistration(
        name=TOOL_NAME,
        mounts={
            DATA_MOUNT: MountDefinition(
                name=DATA_MOUNT,
                storage=storage,
                external_root=external_root,
            )
        },
    )
    return LedgerProjectManifest(
        schema_version=manifest.schema_version,
        project_uuid=manifest.project_uuid,
        project_name=manifest.project_name,
        ledgers=ledgers,
    )


def initialize_project(
    start: Path,
    *,
    project_name: str | None = None,
    storage: StorageChoice = "project",
    external_root: str | None = None,
) -> ProjectPaths:
    """Register reviewledger and initialize its bound storage."""
    root = _project_root(start)
    if storage == "external" and not external_root:
        raise ReviewLedgerConfigError("external storage requires --external-root")
    if storage != "external" and external_root is not None:
        raise ReviewLedgerConfigError(
            "--external-root is only valid with --storage external"
        )

    manifest_path = root / ".ledger" / "ledger.toml"
    if manifest_path.is_file():
        loaded = load_ledger_project(root)
        manifest = _with_registration(
            loaded.manifest,
            storage=storage,
            external_root=external_root,
        )
    else:
        manifest = _new_manifest(
            root,
            project_name=project_name,
            storage=storage,
            external_root=external_root,
        )
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    write_ledger_manifest(manifest_path, manifest)

    loaded = load_ledger_project(root)
    layout = resolve_ledger_layout(
        loaded.locator,
        loaded.manifest,
        TOOL_NAME,
        local_overrides=loaded.local_overrides,
    )
    initialize_config_binding(layout)
    mount = layout.mounts[DATA_MOUNT]
    if mount.storage == "external" and mount.root is not None:
        initialize_external_store(mount.root)
    initialize_storage_binding(mount)
    config_text = (
        "# Project-local reviewledger configuration.\n"
        "config_version = 1\n\n"
        "[ledger]\n"
        f'code = "{LEDGER_CODE}"\n'
        f'name = "{TOOL_NAME}"\n'
    )
    atomic_write_text(layout.tool_config_path, config_text)
    return ProjectPaths(
        project_root=root,
        manifest_path=manifest_path,
        config_path=layout.tool_config_path,
        data_path=mount.path,
        project_uuid=layout.project_uuid,
    )


def load_project_paths(start: Path) -> ProjectPaths:
    """Resolve an initialized reviewledger project without writing."""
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
        raise ReviewLedgerConfigError(
            "reviewledger is not registered; run 'reviewledger init'"
        ) from exc
    mount = layout.mounts.get(DATA_MOUNT)
    if mount is None:
        raise ReviewLedgerConfigError("reviewledger data mount is missing")
    result = validate_storage_binding(mount)
    if not result.valid:
        raise ReviewLedgerConfigError(
            f"reviewledger storage is not initialized: {result.reason}"
        )
    return ProjectPaths(
        project_root=root,
        manifest_path=loaded.locator.manifest_path,
        config_path=layout.tool_config_path,
        data_path=mount.path,
        project_uuid=layout.project_uuid,
    )
