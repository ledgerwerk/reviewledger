"""reviewledger: persistent review evidence for coding agents."""

try:
    from reviewledger._version import __version__
except ModuleNotFoundError as exc:
    if exc.name != "reviewledger._version":
        raise
    __version__ = "0.0.0+unknown"

from reviewledger.errors import (
    ReviewLedgerConfigError,
    ReviewLedgerError,
    ReviewLedgerGitError,
    ReviewLedgerStorageError,
)
from reviewledger.project import ProjectPaths, initialize_project, load_project_paths
from reviewledger.storage import ArtifactStore

__all__ = [
    "ArtifactStore",
    "ProjectPaths",
    "ReviewLedgerConfigError",
    "ReviewLedgerError",
    "ReviewLedgerGitError",
    "ReviewLedgerStorageError",
    "__version__",
    "initialize_project",
    "load_project_paths",
]
