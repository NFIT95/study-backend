"""Module to store unit tests for v1 generic CRUD and SSE streaming router endpoints."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import orjson
import pytest
from fastapi import Request
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import OperationalError

from study_backend.routers.v1 import router_generic as generic_router_module
from study_backend.routers.v1.auth.dependencies import UserRecord
from study_backend.routers.v1.queries import ResourceNotFoundError
from study_backend.routers.v1.router_generic import (
    create_single_table_records,
    delete_single_table_record,
    get_single_table_records,
    get_single_table_records_stream,
    update_single_table_record,
)


@pytest.fixture
def stub_generic_validators(monkeypatch: pytest.MonkeyPatch) -> tuple[MagicMock, MagicMock]:
    """Stubs ``check_table_names`` and ``ensure_created_at_in_select_cols`` for isolation.

    Args:
        monkeypatch: Pytest fixture used to replace validator helpers on the router module.

    Returns:
        tuple[MagicMock, MagicMock]: Spy mocks for ``check_table_names`` and
        ``ensure_created_at_in_select_cols``.
    """
    mock_check_tables = MagicMock()
    mock_ensure_created_at = MagicMock()
    monkeypatch.setattr(generic_router_module, "check_table_names", mock_check_tables)
    monkeypatch.setattr(
        generic_router_module,
        "ensure_created_at_in_select_cols",
        mock_ensure_created_at,
    )
    return mock_check_tables, mock_ensure_created_at


# ---------------------------------------------------------------------------
# GET /get_records/{table_name}
# ---------------------------------------------------------------------------


async def test_get_single_table_records_returns_paginated_response(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
) -> None:
    """Verifies ``limit + 1`` fetch slices to ``limit`` and sets ``next_cursor``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    mock_check_tables, mock_ensure_created_at = stub_generic_validators
    t1 = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 3, 1, 10, 5, 0, tzinfo=UTC)
    t3 = datetime(2026, 3, 1, 10, 10, 0, tzinfo=UTC)
    cursor = datetime(2026, 3, 1, 9, 0, 0, tzinfo=UTC)

    mock_query_service.get_all_records_from_one_table.return_value = [
        {"id": 1, "created_at": t1},
        {"id": 2, "created_at": t2},
        {"id": 3, "created_at": t3},
    ]

    result = await get_single_table_records(
        request=make_request(path="/v1/get_records/oltp.products"),
        table_name="oltp.products",
        db_request=SimpleNamespace(select_cols=["id", "created_at"]),  # type: ignore[arg-type]
        pagination=SimpleNamespace(limit=2, cursor=cursor),  # type: ignore[arg-type]
        service=mock_query_service,
        current_user=make_user_record(),
    )

    mock_check_tables.assert_called_once_with("oltp.products")
    mock_ensure_created_at.assert_called_once_with(["id", "created_at"])
    mock_query_service.get_all_records_from_one_table.assert_awaited_once_with(
        table_name="oltp.products",
        select_cols=["id", "created_at"],
        limit=3,
        cursor=cursor,
    )
    assert result == {
        "data": [
            {"id": 1, "created_at": t1},
            {"id": 2, "created_at": t2},
        ],
        "metadata": {
            "limit": 2,
            "next_cursor": t2.isoformat(),
        },
    }


async def test_get_single_table_records_sets_none_cursor_on_final_page(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],  # noqa: ARG001
) -> None:
    """Verifies ``next_cursor`` is ``None`` when fewer than ``limit + 1`` rows return.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    t1 = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    mock_query_service.get_all_records_from_one_table.return_value = [
        {"id": 1, "created_at": t1},
    ]

    result = await get_single_table_records(
        request=make_request(path="/v1/get_records/oltp.products"),
        table_name="oltp.products",
        db_request=SimpleNamespace(select_cols=["id", "created_at"]),  # type: ignore[arg-type]
        pagination=SimpleNamespace(limit=5, cursor=None),  # type: ignore[arg-type]
        service=mock_query_service,
        current_user=make_user_record(),
    )

    assert result == {
        "data": [{"id": 1, "created_at": t1}],
        "metadata": {
            "limit": 5,
            "next_cursor": None,
        },
    }


async def test_get_single_table_records_propagates_validation_error_before_query(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
) -> None:
    """Verifies table/column validation failures abort before querying ``QueryService``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    mock_check_tables, _ = stub_generic_validators
    mock_check_tables.side_effect = ResourceNotFoundError("Unknown table")

    with pytest.raises(ResourceNotFoundError, match="Unknown table"):
        await get_single_table_records(
            request=make_request(path="/v1/get_records/oltp.invalid"),
            table_name="oltp.invalid",
            db_request=SimpleNamespace(select_cols=["id", "created_at"]),  # type: ignore[arg-type]
            pagination=SimpleNamespace(limit=10, cursor=None),  # type: ignore[arg-type]
            service=mock_query_service,
            current_user=make_user_record(),
        )

    mock_query_service.get_all_records_from_one_table.assert_not_awaited()


# ---------------------------------------------------------------------------
# GET /get_records/{table_name}/stream
# ---------------------------------------------------------------------------


async def test_get_single_table_records_stream_emits_sse_events_and_headers(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
    make_async_row_stream: Callable[..., AsyncIterator[dict[str, Any]]],
    collect_stream_chunks: Callable[[StreamingResponse], Awaitable[list[bytes]]],
) -> None:
    """Verifies SSE stream sets headers and formats ``datetime``/string cursors and ``Decimal``s.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
        make_async_row_stream: Factory fixture for async row generators.
        collect_stream_chunks: Helper coroutine to drain ``StreamingResponse`` chunks.
    """
    mock_check_tables, mock_ensure_created_at = stub_generic_validators
    t1 = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
    cursor = datetime(2026, 3, 1, 11, 0, 0, tzinfo=UTC)
    rows = [
        {"id": 1, "price": Decimal("19.95"), "created_at": t1},
        {"id": 2, "price": Decimal("25.00"), "created_at": "2026-03-01T12:05:00+00:00"},
    ]
    mock_query_service.get_all_records_from_one_table_stream.return_value = make_async_row_stream(
        rows
    )

    response = await get_single_table_records_stream(
        request=make_request(path="/v1/get_records/oltp.trades/stream"),
        table_name="oltp.trades",
        db_request=SimpleNamespace(select_cols=["id", "price", "created_at"]),  # type: ignore[arg-type]
        service=mock_query_service,
        cursor_dt=cursor,
        current_user=make_user_record(),
    )

    assert isinstance(response, StreamingResponse)
    assert response.media_type == "text/event-stream"
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["X-Accel-Buffering"] == "no"

    chunks = await collect_stream_chunks(response)

    mock_check_tables.assert_called_once_with("oltp.trades")
    mock_ensure_created_at.assert_called_once_with(["id", "price", "created_at"])
    mock_query_service.get_all_records_from_one_table_stream.assert_called_once_with(
        table_name="oltp.trades",
        select_cols=["id", "price", "created_at"],
        cursor=cursor,
    )
    assert len(chunks) == 2
    assert chunks[0] == (
        b"id: "
        + t1.isoformat().encode("utf-8")
        + b"\ndata: "
        + b'{"id":1,"price":"19.95","created_at":"2026-03-01T12:00:00+00:00"}\n\n'
    )
    assert chunks[1] == (
        b"id: 2026-03-01T12:05:00+00:00\ndata: "
        + b'{"id":2,"price":"25.00","created_at":"2026-03-01T12:05:00+00:00"}\n\n'
    )


async def test_get_single_table_records_stream_halts_when_client_disconnects(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],  # noqa: ARG001
    make_async_row_stream: Callable[..., AsyncIterator[dict[str, Any]]],
    collect_stream_chunks: Callable[[StreamingResponse], Awaitable[list[bytes]]],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies stream breaks and logs info as soon as ``request.is_disconnected()`` is True.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
        make_async_row_stream: Factory fixture for async row generators.
        collect_stream_chunks: Helper coroutine to drain ``StreamingResponse`` chunks.
        monkeypatch: Pytest fixture used to simulate client disconnect mid-stream.
        caplog: Pytest fixture used to capture emitted log records.
    """
    rows = [
        {"id": 1, "created_at": "2026-03-01T12:00:00Z"},
        {"id": 2, "created_at": "2026-03-01T12:01:00Z"},
    ]
    mock_query_service.get_all_records_from_one_table_stream.return_value = make_async_row_stream(
        rows
    )
    request = make_request(path="/v1/get_records/oltp.products/stream")
    monkeypatch.setattr(request, "is_disconnected", AsyncMock(side_effect=[False, True]))

    with caplog.at_level(logging.INFO, logger="study_backend.routers.v1.router_generic"):
        response = await get_single_table_records_stream(
            request=request,
            table_name="oltp.products",
            db_request=SimpleNamespace(select_cols=["id", "created_at"]),  # type: ignore[arg-type]
            service=mock_query_service,
            cursor_dt=None,
            current_user=make_user_record(),
        )
        chunks = await collect_stream_chunks(response)

    assert len(chunks) == 1
    assert b'"id":1' in chunks[0]
    assert "Client disconnected. Halting stream for oltp.products." in caplog.messages


@pytest.mark.parametrize(
    ("raised_error", "expected_status", "expected_detail", "expected_level"),
    [
        (
            KeyError("oltp.missing"),
            404,
            "Table or column not found.",
            logging.WARNING,
        ),
        (
            ValueError("Bad cursor value"),
            400,
            "Bad cursor value",
            logging.WARNING,
        ),
        (
            OperationalError("SELECT 1", {}, Exception("db down")),
            500,
            "An internal database error occurred.",
            logging.ERROR,
        ),
    ],
)
async def test_get_single_table_records_stream_emits_sse_error_event_on_exception(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],  # noqa: ARG001
    make_async_row_stream: Callable[..., AsyncIterator[dict[str, Any]]],
    collect_stream_chunks: Callable[[StreamingResponse], Awaitable[list[bytes]]],
    caplog: pytest.LogCaptureFixture,
    raised_error: BaseException,
    expected_status: int,
    expected_detail: str,
    expected_level: int,
) -> None:
    """Verifies handled mid-stream errors yield structured ``event: error`` SSE frames.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
        make_async_row_stream: Factory fixture for async row generators.
        collect_stream_chunks: Helper coroutine to drain ``StreamingResponse`` chunks.
        caplog: Pytest fixture used to capture emitted log records.
        raised_error: Exception raised by the underlying stream generator.
        expected_status: Expected HTTP-equivalent status code in the SSE error payload.
        expected_detail: Expected error detail message in the SSE error payload.
        expected_level: Expected log severity level recorded for the error.
    """
    mock_query_service.get_all_records_from_one_table_stream.return_value = make_async_row_stream(
        [], error=raised_error
    )

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.router_generic"):
        response = await get_single_table_records_stream(
            request=make_request(path="/v1/get_records/oltp.products/stream"),
            table_name="oltp.products",
            db_request=SimpleNamespace(select_cols=["id", "created_at"]),  # type: ignore[arg-type]
            service=mock_query_service,
            cursor_dt=None,
            current_user=make_user_record(),
        )
        chunks = await collect_stream_chunks(response)

    assert len(chunks) == 1
    assert chunks[0].startswith(b"event: error\ndata: ")
    assert chunks[0].endswith(b"\n\n")
    payload = orjson.loads(chunks[0].removeprefix(b"event: error\ndata: ").strip())
    assert payload == {"status": expected_status, "detail": expected_detail}
    assert any(record.levelno == expected_level for record in caplog.records)


async def test_get_single_table_records_stream_logs_and_reraises_cancelled_error(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],  # noqa: ARG001
    make_async_row_stream: Callable[..., AsyncIterator[dict[str, Any]]],
    collect_stream_chunks: Callable[[StreamingResponse], Awaitable[list[bytes]]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies ``asyncio.CancelledError`` logs cancellation and propagates out of the stream.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
        make_async_row_stream: Factory fixture for async row generators.
        collect_stream_chunks: Helper coroutine to drain ``StreamingResponse`` chunks.
        caplog: Pytest fixture used to capture emitted log records.
    """
    mock_query_service.get_all_records_from_one_table_stream.return_value = make_async_row_stream(
        [], error=asyncio.CancelledError()
    )

    with caplog.at_level(logging.INFO, logger="study_backend.routers.v1.router_generic"):
        response = await get_single_table_records_stream(
            request=make_request(path="/v1/get_records/oltp.products/stream"),
            table_name="oltp.products",
            db_request=SimpleNamespace(select_cols=["id", "created_at"]),  # type: ignore[arg-type]
            service=mock_query_service,
            cursor_dt=None,
            current_user=make_user_record(),
        )
        with pytest.raises(asyncio.CancelledError):
            await collect_stream_chunks(response)

    assert "Stream cancelled for oltp.products." in caplog.messages


# ---------------------------------------------------------------------------
# POST /create_records/{table_name}
# ---------------------------------------------------------------------------


async def test_create_single_table_records_inserts_and_returns_count(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
) -> None:
    """Verifies valid insert payload delegates to ``QueryService`` and returns ``inserted_count``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    mock_check_tables, _ = stub_generic_validators
    records_to_insert = [{"name": "Power"}, {"name": "Gas"}]
    created_rows = [{"id": 1, "name": "Power"}, {"id": 2, "name": "Gas"}]
    mock_query_service.insert_records_into_table.return_value = created_rows

    result = await create_single_table_records(
        request=make_request(method="POST", path="/v1/create_records/oltp.products"),
        table_name="oltp.products",
        payload=SimpleNamespace(records=records_to_insert),  # type: ignore[arg-type]
        service=mock_query_service,
        current_user=make_user_record(),
    )

    mock_check_tables.assert_called_once_with("oltp.products")
    mock_query_service.insert_records_into_table.assert_awaited_once_with(
        table_name="oltp.products",
        records=records_to_insert,
    )
    assert result == {
        "data": created_rows,
        "metadata": {
            "inserted_count": 2,
        },
    }


async def test_create_single_table_records_propagates_invalid_table_error(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
) -> None:
    """Verifies invalid table name aborts before calling ``insert_records_into_table``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    mock_check_tables, _ = stub_generic_validators
    mock_check_tables.side_effect = ResourceNotFoundError("Unknown table")

    with pytest.raises(ResourceNotFoundError, match="Unknown table"):
        await create_single_table_records(
            request=make_request(method="POST", path="/v1/create_records/oltp.bad"),
            table_name="oltp.bad",
            payload=SimpleNamespace(records=[{"name": "Power"}]),  # type: ignore[arg-type]
            service=mock_query_service,
            current_user=make_user_record(),
        )

    mock_query_service.insert_records_into_table.assert_not_awaited()


# ---------------------------------------------------------------------------
# PUT /update_records/{table_name}/{record_id}
# ---------------------------------------------------------------------------


async def test_update_single_table_record_updates_and_returns_metadata(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
) -> None:
    """Verifies valid update delegates to ``QueryService`` and returns ``updated_count=1``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    mock_check_tables, _ = stub_generic_validators
    updated_row = {"id": 7, "name": "LNG"}
    mock_query_service.update_record_in_table.return_value = updated_row

    result = await update_single_table_record(
        request=make_request(method="PUT", path="/v1/update_records/oltp.products/7"),
        table_name="oltp.products",
        record_id=7,
        payload=SimpleNamespace(record={"name": "LNG"}),  # type: ignore[arg-type]
        service=mock_query_service,
        current_user=make_user_record(),
    )

    mock_check_tables.assert_called_once_with("oltp.products")
    mock_query_service.update_record_in_table.assert_awaited_once_with(
        table_name="oltp.products",
        record_id=7,
        record={"name": "LNG"},
    )
    assert result == {
        "data": updated_row,
        "metadata": {
            "updated_count": 1,
        },
    }


async def test_update_single_table_record_propagates_invalid_table_error(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
) -> None:
    """Verifies invalid table name aborts before calling ``update_record_in_table``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    mock_check_tables, _ = stub_generic_validators
    mock_check_tables.side_effect = ResourceNotFoundError("Unknown table")

    with pytest.raises(ResourceNotFoundError, match="Unknown table"):
        await update_single_table_record(
            request=make_request(method="PUT", path="/v1/update_records/oltp.bad/1"),
            table_name="oltp.bad",
            record_id=1,
            payload=SimpleNamespace(record={"name": "LNG"}),  # type: ignore[arg-type]
            service=mock_query_service,
            current_user=make_user_record(),
        )

    mock_query_service.update_record_in_table.assert_not_awaited()


# ---------------------------------------------------------------------------
# DELETE /delete_records/{table_name}/{record_id}
# ---------------------------------------------------------------------------


async def test_delete_single_table_record_deletes_and_returns_metadata(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
) -> None:
    """Verifies valid delete delegates to ``QueryService`` and returns ``deleted_count=1``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    mock_check_tables, _ = stub_generic_validators
    deleted_row = {"id": 9, "name": "Coal"}
    mock_query_service.delete_record_from_table.return_value = deleted_row

    result = await delete_single_table_record(
        request=make_request(method="DELETE", path="/v1/delete_records/oltp.products/9"),
        table_name="oltp.products",
        record_id=9,
        service=mock_query_service,
        current_user=make_user_record(),
    )

    mock_check_tables.assert_called_once_with("oltp.products")
    mock_query_service.delete_record_from_table.assert_awaited_once_with(
        table_name="oltp.products",
        record_id=9,
    )
    assert result == {
        "data": deleted_row,
        "metadata": {
            "deleted_count": 1,
        },
    }


async def test_delete_single_table_record_propagates_invalid_table_error(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_generic_validators: tuple[MagicMock, MagicMock],
) -> None:
    """Verifies invalid table name aborts before calling ``delete_record_from_table``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_generic_validators: Pair of spy mocks for table and column validators.
    """
    mock_check_tables, _ = stub_generic_validators
    mock_check_tables.side_effect = ResourceNotFoundError("Unknown table")

    with pytest.raises(ResourceNotFoundError, match="Unknown table"):
        await delete_single_table_record(
            request=make_request(method="DELETE", path="/v1/delete_records/oltp.bad/9"),
            table_name="oltp.bad",
            record_id=9,
            service=mock_query_service,
            current_user=make_user_record(),
        )

    mock_query_service.delete_record_from_table.assert_not_awaited()
