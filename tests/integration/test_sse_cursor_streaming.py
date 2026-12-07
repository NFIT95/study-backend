"""Module to store integration tests for Server-Sent Events cursor streaming against PostgreSQL."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
import sqlalchemy as sa

pytestmark = pytest.mark.integration


def _parse_sse_events(raw_body: str) -> list[dict[str, Any]]:
    """Parse raw ``text/event-stream`` payload into structured SSE frame dictionaries.

    Args:
        raw_body: Decoded SSE response payload string.

    Returns:
        list[dict[str, Any]]: Parsed event frames containing ``id``, ``event``, and ``data``.
    """
    events: list[dict[str, Any]] = []
    for block in raw_body.strip().split("\n\n"):
        if not block.strip():
            continue
        frame: dict[str, Any] = {}
        for line in block.splitlines():
            if line.startswith("id: "):
                frame["id"] = line.removeprefix("id: ")
            elif line.startswith("event: "):
                frame["event"] = line.removeprefix("event: ")
            elif line.startswith("data: "):
                frame["data"] = json.loads(line.removeprefix("data: "))
        if frame:
            events.append(frame)
    return events


async def test_sse_stream_returns_records_and_resumes_from_last_event_id(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
    sync_db_engine: sa.Engine,
) -> None:
    """Verify real async streaming frames and strict resumption via ``Last-Event-ID``.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
        sync_db_engine: Synchronous SQLAlchemy engine used to insert and clean up staggered rows.
    """
    future_base = datetime.now(UTC) + timedelta(hours=2)
    inserted_ids: list[int] = []
    try:
        with sync_db_engine.begin() as conn:
            for offset, code in enumerate(("SSE1", "SSE2", "SSE3"), start=1):
                row_id = conn.execute(
                    sa.text(
                        """
                        INSERT INTO oltp.units_of_measure (code, description, created_at)
                        VALUES (:code, :desc, :created_at)
                        RETURNING id
                        """
                    ),
                    {
                        "code": code,
                        "desc": f"Stream Unit {offset}",
                        "created_at": future_base + timedelta(seconds=offset),
                    },
                ).scalar_one()
                inserted_ids.append(row_id)

        # full stream returns seeded and staggered rows in ascending created_at order
        async with app_client.stream(
            "GET",
            "/v1/get_records/oltp.units_of_measure/stream",
            headers=auth_headers,
            params={"select_cols": ["id", "code", "created_at"]},
        ) as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            assert resp.headers.get("cache-control") == "private, no-store"
            assert resp.headers.get("x-accel-buffering") == "no"
            full_body = (await resp.aread()).decode("utf-8")

        all_events = _parse_sse_events(full_body)
        assert len(all_events) >= 9
        sse1_event = next(ev for ev in all_events if ev["data"]["code"] == "SSE1")
        resume_cursor = sse1_event["id"]

        # resume stream from first staggered row so only newer rows arrive
        async with app_client.stream(
            "GET",
            "/v1/get_records/oltp.units_of_measure/stream",
            headers={**auth_headers, "Last-Event-ID": resume_cursor},
            params={"select_cols": ["id", "code", "created_at"]},
        ) as resumed_resp:
            assert resumed_resp.status_code == 200
            resumed_body = (await resumed_resp.aread()).decode("utf-8")

        resumed_events = _parse_sse_events(resumed_body)
        resumed_codes = [ev["data"]["code"] for ev in resumed_events]
        assert resumed_codes == ["SSE2", "SSE3"]
        assert all(ev["id"] > resume_cursor for ev in resumed_events)
    finally:
        if inserted_ids:
            with sync_db_engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM oltp.units_of_measure WHERE id = ANY(:ids)"),
                    {"ids": inserted_ids},
                )


async def test_sse_stream_rejects_invalid_cursor_header_and_unknown_table(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    """Verify invalid ``Last-Event-ID`` returns 400 and disallowed tables return 404.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
    """
    bad_cursor_resp = await app_client.get(
        "/v1/get_records/oltp.products/stream",
        headers={**auth_headers, "Last-Event-ID": "not-an-iso-timestamp"},
        params={"select_cols": ["id", "created_at"]},
    )
    assert bad_cursor_resp.status_code == 400

    bad_table_resp = await app_client.get(
        "/v1/get_records/oltp.nonexistent_table/stream",
        headers=auth_headers,
        params={"select_cols": ["id", "created_at"]},
    )
    assert bad_table_resp.status_code == 404
