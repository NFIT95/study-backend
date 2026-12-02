"""Module to store global pytest configuration and cross-cutting fixtures."""

import logging
from collections.abc import Iterator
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
def make_mock_redis_client() -> Callable[[], MagicMock]:
    """Provides a factory for creating independent spec-enforced Redis mocks.

    Explicitly binds ``AsyncMock`` to Redis command methods that return
    awaitables via sync wrappers in ``redis-py`` so they can be awaited and
    verified with ``assert_awaited_*``.

    Returns:
        Callable[[], MagicMock]: A zero-argument factory returning a new
        autospec ``Redis`` client mock on each call.
    """

    def _factory() -> MagicMock:
        client = create_autospec(Redis, instance=True)
        client.ping = AsyncMock(return_value=True)
        client.get = AsyncMock(return_value=None)
        client.set = AsyncMock(return_value=True)
        client.setex = AsyncMock(return_value=True)
        client.delete = AsyncMock(return_value=1)
        client.aclose = AsyncMock(return_value=None)
        return client

    return _factory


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
