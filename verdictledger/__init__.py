"""verdictledger: persistent review evidence for coding agents."""

try:
    from verdictledger._version import __version__
except ModuleNotFoundError as exc:
    if exc.name != "verdictledger._version":
        raise
    __version__ = "0.0.0+unknown"

from verdictledger.errors import (
    VerdictLedgerConfigError,
    VerdictLedgerError,
    VerdictLedgerGitError,
    VerdictLedgerStorageError,
)
from verdictledger.project import ProjectPaths, initialize_project, load_project_paths
from verdictledger.storage import ArtifactStore

__all__ = [
    "ArtifactStore",
    "ProjectPaths",
    "VerdictLedgerConfigError",
    "VerdictLedgerError",
    "VerdictLedgerGitError",
    "VerdictLedgerStorageError",
    "__version__",
    "initialize_project",
    "load_project_paths",
]
