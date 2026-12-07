"""Module to store global pytest configuration and cross-cutting fixtures."""

import logging
from collections.abc import Awaitable, Callable, Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from fastapi import Request


@pytest.fixture(autouse=True)
def enable_study_backend_log_propagation() -> Iterator[None]:
    """Enables log propagation on the ``study_backend`` logger for ``caplog``.

    Temporarily overrides ``propagate = False`` set by application logging
    configuration so that ``pytest``'s ``caplog`` fixture can capture records
    emitted under ``study_backend.*``, restoring the original value on
    teardown.

    Yields:
        None: Control to the test while log propagation is enabled.
    """
    pkg_logger = logging.getLogger("study_backend")
    original_propagate = pkg_logger.propagate
    pkg_logger.propagate = True
    try:
        yield
    finally:
        pkg_logger.propagate = original_propagate


@pytest.fixture
def make_mock_db_result() -> Callable[..., MagicMock]:
    """Provides a factory for mocking SQLAlchemy ``CursorResult`` mapping lookups.

    Returns:
        Callable[..., MagicMock]: A factory accepting optional ``first_row``
        and ``all_rows`` keyword arguments and returning a mock result whose
        ``mappings().first()`` and ``mappings().all()`` return those rows.
    """

    def _factory(
        *,
        first_row: dict[str, Any] | None = None,
        all_rows: list[dict[str, Any]] | None = None,
    ) -> MagicMock:
        result = MagicMock()
        mappings = MagicMock()
        mappings.first.return_value = first_row
        mappings.all.return_value = all_rows if all_rows is not None else []
        result.mappings.return_value = mappings
        return result

    return _factory


@pytest.fixture
def make_request() -> Callable[..., Request]:
    """Provides a factory for constructing minimal ASGI-backed ``Request`` objects.

    Returns:
        Callable[..., Request]: A factory accepting optional ``method``,
        ``path``, ``headers``, and ``receive`` keyword arguments and returning
        a ``fastapi.Request`` instance.
    """

    def _factory(
        method: str = "GET",
        path: str = "/v1/trades",
        headers: dict[str, str] | None = None,
        receive: Callable[[], Awaitable[dict[str, Any]]] | None = None,
    ) -> Request:
        raw_headers = [
            (key.lower().encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": b"",
            "headers": raw_headers,
        }
        if receive is None:

            async def _default_receive() -> dict[str, Any]:
                return {"type": "http.request", "body": b"", "more_body": False}

            receive = _default_receive
        return Request(scope, receive=receive)

    return _factory
