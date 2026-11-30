"""Module to store custom and reusable exceptions for API server!"""


class ResourceNotFoundError(Exception):
    """Raised when a requested table or column does not exist."""


class InvalidQueryError(Exception):
    """Raised when query parameters fail domain validation."""
