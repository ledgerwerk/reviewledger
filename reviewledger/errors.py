"""Reviewledger exception taxonomy."""


class ReviewLedgerError(Exception):
    """Base error for all reviewledger failures."""

    code = "REVIEWLEDGER_ERROR"


class ReviewLedgerConfigError(ReviewLedgerError):
    """Project configuration or initialization is invalid."""

    code = "REVIEWLEDGER_CONFIG_ERROR"


class ReviewLedgerGitError(ReviewLedgerError):
    """Git state could not be inspected or captured."""

    code = "REVIEWLEDGER_GIT_ERROR"


class ReviewLedgerStorageError(ReviewLedgerError):
    """A reviewledger record could not be stored or loaded."""

    code = "REVIEWLEDGER_STORAGE_ERROR"
