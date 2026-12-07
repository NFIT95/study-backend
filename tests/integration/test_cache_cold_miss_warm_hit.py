"""Module to store integration tests proving cold cache misses populate Redis and warm hits bypass PostgreSQL."""

import httpx
import pytest
import sqlalchemy as sa
from redis.asyncio import Redis as AsyncRedis

pytestmark = pytest.mark.integration


async def test_cold_miss_populates_non_auth_redis_and_warm_hit_serves_cached_value(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
    admin_redis_clients: dict[int, AsyncRedis],
    sync_db_engine: sa.Engine,
) -> None:
    """Verify first GET caches in Redis DB 1 and second GET serves Redis even after direct DB edit.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
        admin_redis_clients: Admin Redis clients for inspecting and flushing Redis DBs.
        sync_db_engine: Synchronous SQLAlchemy engine used to mutate and restore PostgreSQL.
    """
    non_auth_redis = admin_redis_clients[1]
    assert await non_auth_redis.dbsize() == 0

    params = {"select_cols": ["id", "code", "description", "created_at"]}

    # cold miss populates non-auth redis database
    first_resp = await app_client.get(
        "/v1/get_records/oltp.units_of_measure",
        headers=auth_headers,
        params=params,
    )
    assert first_resp.status_code == 200
    first_rows = first_resp.json()["data"]
    target_row = next(row for row in first_rows if row["code"] == "KL")
    original_description: str = target_row["description"]

    keys = await non_auth_redis.keys("non_auth:study_backend:v1:records:oltp.units_of_measure:*")
    assert len(keys) == 1
    ttl = await non_auth_redis.ttl(keys[0])
    assert 0 < ttl <= 180

    # mutate row directly in postgres bypassing api and cache invalidation
    direct_db_value = "Mutated Directly In Postgres"
    try:
        with sync_db_engine.begin() as conn:
            conn.execute(
                sa.text("UPDATE oltp.units_of_measure SET description = :desc WHERE code = 'KL'"),
                {"desc": direct_db_value},
            )

        # warm hit serves stale cached value from redis rather than postgres
        second_resp = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params=params,
        )
        assert second_resp.status_code == 200
        cached_row = next(row for row in second_resp.json()["data"] if row["code"] == "KL")
        assert cached_row["description"] == original_description

        # flushing redis forces a fresh read from postgres
        await non_auth_redis.flushdb()
        third_resp = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params=params,
        )
        assert third_resp.status_code == 200
        refreshed_row = next(row for row in third_resp.json()["data"] if row["code"] == "KL")
        assert refreshed_row["description"] == direct_db_value
    finally:
        with sync_db_engine.begin() as conn:
            conn.execute(
                sa.text("UPDATE oltp.units_of_measure SET description = :desc WHERE code = 'KL'"),
                {"desc": original_description},
            )
