"""Verdictledger exception taxonomy."""


class VerdictLedgerError(Exception):
    """Base error for all verdictledger failures."""

    code = "VERDICTLEDGER_ERROR"


class VerdictLedgerConfigError(VerdictLedgerError):
    """Project configuration or initialization is invalid."""

    code = "VERDICTLEDGER_CONFIG_ERROR"


class VerdictLedgerGitError(VerdictLedgerError):
    """Git state could not be inspected or captured."""

    code = "VERDICTLEDGER_GIT_ERROR"


class VerdictLedgerStorageError(VerdictLedgerError):
    """A verdictledger record could not be stored or loaded."""

    code = "VERDICTLEDGER_STORAGE_ERROR"
