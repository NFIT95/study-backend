"""Module to store global pytest configuration and cross-cutting fixtures."""

import logging
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest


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
