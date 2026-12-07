"""Module to store integration tests verifying distinct queries produce isolated Redis cache keys."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import sqlalchemy as sa
from redis.asyncio import Redis as AsyncRedis

pytestmark = pytest.mark.integration


async def test_single_table_cache_keys_isolate_columns_limit_and_cursor(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
    admin_redis_clients: dict[int, AsyncRedis],
    sync_db_engine: sa.Engine,
) -> None:
    """Verify changing ``select_cols``, ``limit``, or ``cursor`` creates distinct DB 1 keys.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
        admin_redis_clients: Admin Redis clients for inspecting non-auth Redis DB 1.
        sync_db_engine: Synchronous SQLAlchemy engine used to insert and remove test rows.
    """
    non_auth_redis = admin_redis_clients[1]
    assert await non_auth_redis.dbsize() == 0

    future_base = datetime.now(UTC) + timedelta(hours=1)
    inserted_ids: list[int] = []
    try:
        with sync_db_engine.begin() as conn:
            for offset, code in enumerate(("ISO1", "ISO2", "ISO3"), start=1):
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
                        "desc": f"Isolation Unit {offset}",
                        "created_at": future_base + timedelta(seconds=offset),
                    },
                ).scalar_one()
                inserted_ids.append(row_id)

        # query with code column and smaller limit
        resp_cols_a = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params={"select_cols": ["id", "code", "created_at"], "limit": 2},
        )
        assert resp_cols_a.status_code == 200
        assert set(resp_cols_a.json()["data"][0].keys()) == {"id", "code", "created_at"}
        assert len(resp_cols_a.json()["data"]) == 2

        # query with different selected columns and same limit
        resp_cols_b = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params={"select_cols": ["id", "description", "created_at"], "limit": 2},
        )
        assert resp_cols_b.status_code == 200
        assert set(resp_cols_b.json()["data"][0].keys()) == {"id", "description", "created_at"}

        # query with larger limit and same columns as first request
        resp_limit = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params={"select_cols": ["id", "code", "created_at"], "limit": 4},
        )
        assert resp_limit.status_code == 200
        assert len(resp_limit.json()["data"]) == 4

        # query with explicit cursor filtering strictly after first staggered row
        cursor_iso = (future_base + timedelta(seconds=1)).isoformat()
        resp_cursor = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params={
                "select_cols": ["id", "code", "created_at"],
                "limit": 4,
                "cursor": cursor_iso,
            },
        )
        assert resp_cursor.status_code == 200
        cursor_codes = [row["code"] for row in resp_cursor.json()["data"]]
        assert cursor_codes == ["ISO2", "ISO3"]

        assert await non_auth_redis.dbsize() == 4
    finally:
        if inserted_ids:
            with sync_db_engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM oltp.units_of_measure WHERE id = ANY(:ids)"),
                    {"ids": inserted_ids},
                )


async def test_enriched_trades_cache_keys_isolate_filter_values(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
    admin_redis_clients: dict[int, AsyncRedis],
) -> None:
    """Verify enriched queries with different ``IN`` filters store and serve separate keys.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
        admin_redis_clients: Admin Redis clients for inspecting non-auth Redis DB 1.
    """
    non_auth_redis = admin_redis_clients[1]
    assert await non_auth_redis.dbsize() == 0

    base_params = {
        "trades_to_select_cols": ["id", "direction", "created_at"],
        "products_to_select_cols": ["name"],
        "counterparty_to_select_cols": ["name"],
    }

    buy_resp = await app_client.get(
        "/v1/get_trades_records_enriched",
        headers=auth_headers,
        params={**base_params, "direction_filter_values": ["BUY"]},
    )
    sell_resp = await app_client.get(
        "/v1/get_trades_records_enriched",
        headers=auth_headers,
        params={**base_params, "direction_filter_values": ["SELL"]},
    )

    assert buy_resp.status_code == 200
    assert sell_resp.status_code == 200
    buy_rows = buy_resp.json()["data"]
    sell_rows = sell_resp.json()["data"]
    assert buy_rows and all(row["trades_direction"] == "BUY" for row in buy_rows)
    assert sell_rows and all(row["trades_direction"] == "SELL" for row in sell_rows)
    assert await non_auth_redis.dbsize() == 2
