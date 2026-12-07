"""Module to store unit tests for v1 router FastAPI dependencies."""

import logging
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, status

from study_backend.routers.v1 import dependencies as v1_deps_module
from study_backend.routers.v1.dependencies import (
    get_query_cursor_from_header,
    get_query_service,
)


async def test_get_query_service_wires_dependencies(
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies ``get_query_service`` constructs ``QueryService`` with injected deps.

    Args:
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        monkeypatch: Pytest fixture used to spy on ``QueryService``.
    """
    mock_service_instance = MagicMock()
    mock_service_cls = MagicMock(return_value=mock_service_instance)
    monkeypatch.setattr(v1_deps_module, "QueryService", mock_service_cls)

    service = await get_query_service(
        connection=mock_async_connection,
        non_auth_redis_cache_client=mock_redis_client,
    )

    assert service is mock_service_instance
    mock_service_cls.assert_called_once_with(
        connection=mock_async_connection,
        redis_client=mock_redis_client,
        metadata=v1_deps_module.metadata,
    )


def test_get_query_cursor_from_header_defaults_to_none() -> None:
    """Verifies calling ``get_query_cursor_from_header`` with no argument returns ``None``."""
    assert get_query_cursor_from_header() is None


@pytest.mark.parametrize("raw_header", [None, ""])
def test_get_query_cursor_from_header_returns_none_when_missing_or_empty(
    raw_header: str | None,
) -> None:
    """Verifies ``None`` or an empty ``Last-Event-ID`` header returns ``None``.

    Args:
        raw_header: Missing or empty header value under test.
    """
    assert get_query_cursor_from_header(last_event_id=raw_header) is None


@pytest.mark.parametrize(
    ("raw_header", "expected_dt"),
    [
        (
            "2026-01-15T10:30:00Z",
            datetime(2026, 1, 15, 10, 30, 0, tzinfo=UTC),
        ),
        (
            "2026-01-15T10:30:00.123456+02:00",
            datetime(2026, 1, 15, 10, 30, 0, 123456, tzinfo=timezone(timedelta(hours=2))),
        ),
        (
            "2026-01-15T10:30:00",
            datetime(2026, 1, 15, 10, 30, 0),  # noqa: DTZ001
        ),
    ],
)
def test_get_query_cursor_from_header_parses_valid_iso_timestamps(
    raw_header: str,
    expected_dt: datetime,
) -> None:
    """Verifies valid ISO 8601 header values parse into the expected ``datetime``.

    Args:
        raw_header: Valid ISO 8601 timestamp string.
        expected_dt: Expected parsed ``datetime`` object.
    """
    result = get_query_cursor_from_header(last_event_id=raw_header)

    assert result == expected_dt


@pytest.mark.parametrize(
    "invalid_header",
    [
        "not-a-timestamp",
        "2026-13-45T99:99:99Z",
        "1705314600",
        "   ",
    ],
)
def test_get_query_cursor_from_header_raises_400_on_invalid_format(
    caplog: pytest.LogCaptureFixture,
    invalid_header: str,
) -> None:
    """Verifies malformed ``Last-Event-ID`` values log a warning and raise ``400 Bad Request``.

    Args:
        caplog: Pytest fixture used to capture emitted log records.
        invalid_header: Non-ISO-8601 string passed as ``Last-Event-ID``.
    """
    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.dependencies"):
        with pytest.raises(HTTPException) as exc_info:
            get_query_cursor_from_header(last_event_id=invalid_header)

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    assert exc_info.value.detail == "Invalid Last-Event-ID format. Expected ISO 8601 timestamp."
    assert any(
        f"Invalid Last-Event-ID header '{invalid_header}':" in msg for msg in caplog.messages
    )
