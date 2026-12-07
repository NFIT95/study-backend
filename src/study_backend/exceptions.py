"""Module to store custom and reusable exceptions for API server!"""


class ResourceNotFoundError(Exception):
    """Raised when a requested table or column does not exist."""


class InvalidQueryError(Exception):
    """Raised when query parameters fail domain validation."""


class RecordConflictError(Exception):
    """Raised when an insert violates a unique or foreign-key constraint."""


class InvalidRecordDataError(Exception):
    """Raised when record values fail type binding or data constraints."""


class RecordNotFoundError(Exception):
    """Raised when a target record ID does not exist in the table."""
