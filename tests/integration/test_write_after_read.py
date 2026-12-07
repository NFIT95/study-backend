"""Module to store integration tests verifying writes invalidate cached reads in Redis DB 1."""

import httpx
import pytest
import sqlalchemy as sa
from redis.asyncio import Redis as AsyncRedis

from study_backend.routers.v1.queries_utils import ENRICHED_TRADES_CACHE_TABLE

pytestmark = pytest.mark.integration


async def test_insert_update_delete_invalidate_single_table_cache(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
    admin_redis_clients: dict[int, AsyncRedis],
    sync_db_engine: sa.Engine,
) -> None:
    """Verify POST, PUT, and DELETE invalidate cached ``oltp.units_of_measure`` reads.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
        admin_redis_clients: Admin Redis clients for inspecting non-auth Redis DB 1.
        sync_db_engine: Synchronous SQLAlchemy engine used for teardown cleanup.
    """
    non_auth_redis = admin_redis_clients[1]
    get_params = {"select_cols": ["id", "code", "description", "created_at"]}
    key_pattern = "non_auth:study_backend:v1:records:oltp.units_of_measure:*"
    created_id: int | None = None

    try:
        # warm cache before insert
        warm_resp = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params=get_params,
        )
        assert warm_resp.status_code == 200
        assert len(await non_auth_redis.keys(key_pattern)) == 1

        # insert invalidates cache and subsequent read sees the new row immediately
        create_resp = await app_client.post(
            "/v1/create_records/oltp.units_of_measure",
            headers=auth_headers,
            json={"records": [{"code": "WAR1", "description": "Before Update"}]},
        )
        assert create_resp.status_code == 201
        created_id = create_resp.json()["data"][0]["id"]
        assert await non_auth_redis.keys(key_pattern) == []

        after_insert = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params=get_params,
        )
        assert after_insert.status_code == 200
        inserted_row = next(row for row in after_insert.json()["data"] if row["id"] == created_id)
        assert inserted_row["description"] == "Before Update"
        assert len(await non_auth_redis.keys(key_pattern)) == 1

        # update invalidates cache and subsequent read sees updated description immediately
        update_resp = await app_client.put(
            f"/v1/update_records/oltp.units_of_measure/{created_id}",
            headers=auth_headers,
            json={"record": {"description": "After Update"}},
        )
        assert update_resp.status_code == 200
        assert await non_auth_redis.keys(key_pattern) == []

        after_update = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params=get_params,
        )
        assert after_update.status_code == 200
        updated_row = next(row for row in after_update.json()["data"] if row["id"] == created_id)
        assert updated_row["description"] == "After Update"
        assert len(await non_auth_redis.keys(key_pattern)) == 1

        # delete invalidates cache and subsequent read no longer returns the row
        delete_resp = await app_client.delete(
            f"/v1/delete_records/oltp.units_of_measure/{created_id}",
            headers=auth_headers,
        )
        assert delete_resp.status_code == 200
        deleted_id = created_id
        created_id = None
        assert await non_auth_redis.keys(key_pattern) == []

        after_delete = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params=get_params,
        )
        assert after_delete.status_code == 200
        assert all(row["id"] != deleted_id for row in after_delete.json()["data"])
    finally:
        if created_id is not None:
            with sync_db_engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM oltp.units_of_measure WHERE id = :record_id"),
                    {"record_id": created_id},
                )


async def test_product_update_invalidates_dependent_enriched_trades_cache(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
    admin_redis_clients: dict[int, AsyncRedis],
    sync_db_engine: sa.Engine,
) -> None:
    """Verify updating ``oltp.products`` invalidates both direct and enriched trades caches.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
        admin_redis_clients: Admin Redis clients for inspecting non-auth Redis DB 1.
        sync_db_engine: Synchronous SQLAlchemy engine used to restore the product name.
    """
    non_auth_redis = admin_redis_clients[1]
    enriched_pattern = f"non_auth:study_backend:v1:records:{ENRICHED_TRADES_CACHE_TABLE}:*"
    product_pattern = "non_auth:study_backend:v1:records:oltp.products:*"

    # warm both single-table and enriched caches
    product_resp = await app_client.get(
        "/v1/get_records/oltp.products",
        headers=auth_headers,
        params={"select_cols": ["id", "name", "created_at"]},
    )
    assert product_resp.status_code == 200
    target_product = next(row for row in product_resp.json()["data"] if row["id"] == 1)
    original_name: str = target_product["name"]

    enriched_params = {
        "trades_to_select_cols": ["id", "product_id", "created_at"],
        "products_to_select_cols": ["name"],
        "counterparty_to_select_cols": ["name"],
    }
    enriched_before = await app_client.get(
        "/v1/get_trades_records_enriched",
        headers=auth_headers,
        params=enriched_params,
    )
    assert enriched_before.status_code == 200
    assert len(await non_auth_redis.keys(product_pattern)) == 1
    assert len(await non_auth_redis.keys(enriched_pattern)) == 1

    updated_name = "Brent Crude Integration Updated"
    try:
        update_resp = await app_client.put(
            "/v1/update_records/oltp.products/1",
            headers=auth_headers,
            json={"record": {"name": updated_name}},
        )
        assert update_resp.status_code == 200
        assert await non_auth_redis.keys(product_pattern) == []
        assert await non_auth_redis.keys(enriched_pattern) == []

        enriched_after = await app_client.get(
            "/v1/get_trades_records_enriched",
            headers=auth_headers,
            params=enriched_params,
        )
        assert enriched_after.status_code == 200
        matching = [row for row in enriched_after.json()["data"] if row["trades_product_id"] == 1]
        assert matching
        assert all(row["products_name"] == updated_name for row in matching)
    finally:
        with sync_db_engine.begin() as conn:
            conn.execute(
                sa.text("UPDATE oltp.products SET name = :name WHERE id = 1"),
                {"name": original_name},
            )
