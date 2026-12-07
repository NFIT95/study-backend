"""Integration tests for SSE streaming over live PostgreSQL and Last-Event-ID resumption."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import orjson
import pytest
import redis.asyncio as aioredis
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.seed import seed_product, seed_trade_graph, seed_user


def _parse_sse_events(raw_body: str) -> list[dict[str, Any]]:
    """Parses a raw ``text/event-stream`` response body into structured event dicts.

    Args:
        raw_body: Decoded UTF-8 SSE payload containing ``\\n\\n``-delimited frames.

    Returns:
        list[dict[str, Any]]: Parsed event dictionaries containing optional
        ``"id"``, ``"event"``, and JSON-decoded ``"data"`` keys.
    """
    events: list[dict[str, Any]] = []
    for block in raw_body.split("\n\n"):
        stripped = block.strip()
        if not stripped:
            continue

        event: dict[str, Any] = {}
        for line in stripped.splitlines():
            if line.startswith("id: "):
                event["id"] = line.removeprefix("id: ")
            elif line.startswith("event: "):
                event["event"] = line.removeprefix("event: ")
            elif line.startswith("data: "):
                event["data"] = orjson.loads(line.removeprefix("data: "))
        events.append(event)
    return events


@pytest.fixture
async def auth_headers(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
) -> dict[str, str]:
    """Seeds an active user, logs in, and returns a Bearer ``Authorization`` header dict.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.

    Returns:
        dict[str, str]: Header dictionary containing a valid Bearer token.
    """
    await seed_user(
        db_connection,
        username="sse_tester",
        password="StrongPassword123!",
        is_active=True,
    )
    login_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "sse_tester", "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def test_sse_stream_emits_ordered_events_with_headers_and_bypasses_non_auth_redis(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    non_auth_redis_client: aioredis.Redis,
    auth_headers: dict[str, str],
) -> None:
    """Verifies SSE stream orders rows by ``created_at``, sets headers, and skips Redis DB 1.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        non_auth_redis_client: Redis client bound to DB 1 (non-auth cache).
        auth_headers: Authenticated Bearer token headers.
    """
    base_ts = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    # Seed out of chronological order to verify server-side ORDER BY created_at ASC.
    await seed_product(db_connection, name="Third", created_at=base_ts + timedelta(minutes=2))
    await seed_product(db_connection, name="First", created_at=base_ts)
    await seed_product(db_connection, name="Second", created_at=base_ts + timedelta(minutes=1))

    async with async_client.stream(
        "GET",
        "/v1/get_records/oltp.products/stream",
        params={"select_cols": ["id", "name", "created_at"]},
        headers=auth_headers,
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-accel-buffering"] == "no"
        raw_body = (await response.aread()).decode("utf-8")

    events = _parse_sse_events(raw_body)
    assert [event["data"]["name"] for event in events] == ["First", "Second", "Third"]
    for event in events:
        assert datetime.fromisoformat(event["id"]) == datetime.fromisoformat(
            event["data"]["created_at"]
        )

    non_auth_keys = [key async for key in non_auth_redis_client.scan_iter(match="*")]
    assert non_auth_keys == []


async def test_sse_stream_serializes_decimal_and_utc_datetime_frames(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    auth_headers: dict[str, str],
) -> None:
    """Verifies ``Decimal`` and timezone-aware ``datetime`` values frame cleanly over SSE.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        auth_headers: Authenticated Bearer token headers.
    """
    trade_ts = datetime(2026, 3, 5, 14, 30, 0, 123456, tzinfo=UTC)
    seeded = await seed_trade_graph(
        db_connection,
        direction="BUY",
        price=Decimal("123.45"),
        created_at=trade_ts,
    )

    async with async_client.stream(
        "GET",
        "/v1/get_records/oltp.trades/stream",
        params={"select_cols": ["id", "price", "created_at"]},
        headers=auth_headers,
    ) as response:
        assert response.status_code == 200
        raw_body = (await response.aread()).decode("utf-8")

    events = _parse_sse_events(raw_body)
    assert len(events) == 1
    frame = events[0]
    assert datetime.fromisoformat(frame["id"]) == trade_ts
    assert frame["data"]["id"] == seeded["trade"]["id"]
    assert frame["data"]["price"] == "123.45"
    assert datetime.fromisoformat(frame["data"]["created_at"]) == trade_ts


async def test_sse_stream_resumes_strictly_after_last_event_id(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    auth_headers: dict[str, str],
) -> None:
    """Verifies ``Last-Event-ID`` resumes streaming strictly after the given cursor timestamp.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        auth_headers: Authenticated Bearer token headers.
    """
    base_ts = datetime(2026, 3, 2, 8, 0, 0, tzinfo=UTC)
    await seed_product(db_connection, name="P1", created_at=base_ts)
    await seed_product(db_connection, name="P2", created_at=base_ts + timedelta(seconds=10))
    await seed_product(db_connection, name="P3", created_at=base_ts + timedelta(seconds=20))

    params = {"select_cols": ["id", "name", "created_at"]}

    # Initial full stream.
    async with async_client.stream(
        "GET",
        "/v1/get_records/oltp.products/stream",
        params=params,
        headers=auth_headers,
    ) as initial_resp:
        assert initial_resp.status_code == 200
        all_events = _parse_sse_events((await initial_resp.aread()).decode("utf-8"))

    assert [e["data"]["name"] for e in all_events] == ["P1", "P2", "P3"]

    # Resume from P1's event ID -> should yield only P2 and P3.
    async with async_client.stream(
        "GET",
        "/v1/get_records/oltp.products/stream",
        params=params,
        headers={**auth_headers, "Last-Event-ID": all_events[0]["id"]},
    ) as resumed_resp:
        assert resumed_resp.status_code == 200
        resumed_events = _parse_sse_events((await resumed_resp.aread()).decode("utf-8"))

    assert [e["data"]["name"] for e in resumed_events] == ["P2", "P3"]

    # Resume from P3's event ID -> caught up, should yield no events.
    async with async_client.stream(
        "GET",
        "/v1/get_records/oltp.products/stream",
        params=params,
        headers={**auth_headers, "Last-Event-ID": all_events[-1]["id"]},
    ) as caught_up_resp:
        assert caught_up_resp.status_code == 200
        caught_up_events = _parse_sse_events((await caught_up_resp.aread()).decode("utf-8"))

    assert caught_up_events == []


async def test_sse_stream_rejects_invalid_last_event_id_with_400(
    async_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    """Verifies a malformed ``Last-Event-ID`` header fails with ``400 Bad Request``.

    Args:
        async_client: Live ASGI HTTP client.
        auth_headers: Authenticated Bearer token headers.
    """
    response = await async_client.get(
        "/v1/get_records/oltp.products/stream",
        params={"select_cols": ["id", "name", "created_at"]},
        headers={**auth_headers, "Last-Event-ID": "not-an-iso-timestamp"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid Last-Event-ID format. Expected ISO 8601 timestamp."


async def test_sse_stream_handles_empty_table_cleanly(
    async_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    """Verifies streaming an empty table returns ``200`` with zero SSE frames.

    Args:
        async_client: Live ASGI HTTP client.
        auth_headers: Authenticated Bearer token headers.
    """
    async with async_client.stream(
        "GET",
        "/v1/get_records/oltp.products/stream",
        params={"select_cols": ["id", "name", "created_at"]},
        headers=auth_headers,
    ) as response:
        assert response.status_code == 200
        raw_body = (await response.aread()).decode("utf-8")

    assert _parse_sse_events(raw_body) == []
