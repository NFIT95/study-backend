"""Module to store integration tests for three-tier read-through caching, enriched joins, and CRUD."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.routers.v1.queries import QueryService
from study_backend.routers.v1.queries_utils import generate_cache_key
from tests.integration.seed import (
    seed_delivery_graph,
    seed_product,
    seed_trade_graph,
)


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
        username="crud_tester",
        password="StrongPassword123!",
        is_active=True,
    )
    login_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "crud_tester", "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def reflected_oltp_metadata(db_connection: AsyncConnection) -> MetaData:
    """Reflects the live migrated ``oltp`` schema into an isolated ``MetaData`` registry.

    Args:
        db_connection: Active connection to the migrated test database.

    Returns:
        MetaData: ``MetaData`` populated with all tables in schema ``oltp``.
    """
    md = MetaData()
    await db_connection.run_sync(md.reflect, schema="oltp")
    return md


# ---------------------------------------------------------------------------
# Three-Tier Read-Through Loop (FastAPI <-> Redis DB 1 <-> PostgreSQL)
# ---------------------------------------------------------------------------


async def test_single_table_read_through_populates_redis_and_serves_warm_hit(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    non_auth_redis_client: aioredis.Redis,
    auth_headers: dict[str, str],
) -> None:
    """Verifies cold PostgreSQL read populates Redis DB 1 and warm read bypasses PostgreSQL.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        non_auth_redis_client: Redis client bound to DB 1 (non-auth cache).
        auth_headers: Authenticated Bearer token headers.
    """
    t1 = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 3, 1, 10, 5, 0, tzinfo=UTC)
    p1 = await seed_product(db_connection, name="Power", category="Energy", created_at=t1)
    await seed_product(db_connection, name="Gas", category="Energy", created_at=t2)

    select_cols = ["id", "name", "created_at"]
    # Router queries limit + 1 to detect whether a next page exists.
    expected_cache_key = generate_cache_key(select_cols, 11, None, "oltp.products")
    assert await non_auth_redis_client.get(expected_cache_key) is None

    # 1. Cold read hits PostgreSQL and populates Redis DB 1.
    cold_resp = await async_client.get(
        "/v1/get_records/oltp.products",
        params={"select_cols": select_cols, "limit": 10},
        headers=auth_headers,
    )
    assert cold_resp.status_code == 200
    cold_body = cold_resp.json()
    assert [row["name"] for row in cold_body["data"]] == ["Power", "Gas"]
    assert cold_body["metadata"] == {"limit": 10, "next_cursor": None}

    assert await non_auth_redis_client.get(expected_cache_key) is not None
    ttl = await non_auth_redis_client.ttl(expected_cache_key)
    assert 0 < ttl <= 300

    # 2. Mutate PostgreSQL out-of-band; warm read must still return cached Redis value.
    await db_connection.execute(
        text("UPDATE oltp.products SET name = 'Power_Updated_In_PG' WHERE id = :id"),
        {"id": p1["id"]},
    )
    await db_connection.commit()

    warm_resp = await async_client.get(
        "/v1/get_records/oltp.products",
        params={"select_cols": select_cols, "limit": 10},
        headers=auth_headers,
    )
    assert warm_resp.status_code == 200
    assert [row["name"] for row in warm_resp.json()["data"]] == ["Power", "Gas"]

    # 3. Evict the cache key; next read falls back to PostgreSQL and sees the updated row.
    await non_auth_redis_client.delete(expected_cache_key)
    refreshed_resp = await async_client.get(
        "/v1/get_records/oltp.products",
        params={"select_cols": select_cols, "limit": 10},
        headers=auth_headers,
    )
    assert refreshed_resp.status_code == 200
    assert [row["name"] for row in refreshed_resp.json()["data"]] == [
        "Power_Updated_In_PG",
        "Gas",
    ]


async def test_single_table_cursor_pagination_walks_all_pages_in_order(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    non_auth_redis_client: aioredis.Redis,
    auth_headers: dict[str, str],
) -> None:
    """Verifies cursor pagination returns ordered slices and caches each page separately.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        non_auth_redis_client: Redis client bound to DB 1 (non-auth cache).
        auth_headers: Authenticated Bearer token headers.
    """
    base_ts = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)
    await seed_product(db_connection, name="P1", created_at=base_ts)
    await seed_product(db_connection, name="P2", created_at=base_ts + timedelta(minutes=1))
    await seed_product(db_connection, name="P3", created_at=base_ts + timedelta(minutes=2))

    select_cols = ["id", "name", "created_at"]

    page_1 = await async_client.get(
        "/v1/get_records/oltp.products",
        params={"select_cols": select_cols, "limit": 2},
        headers=auth_headers,
    )
    assert page_1.status_code == 200
    body_1 = page_1.json()
    assert [row["name"] for row in body_1["data"]] == ["P1", "P2"]
    next_cursor = body_1["metadata"]["next_cursor"]
    assert next_cursor is not None

    page_2 = await async_client.get(
        "/v1/get_records/oltp.products",
        params={"select_cols": select_cols, "limit": 2, "cursor": next_cursor},
        headers=auth_headers,
    )
    assert page_2.status_code == 200
    body_2 = page_2.json()
    assert [row["name"] for row in body_2["data"]] == ["P3"]
    assert body_2["metadata"]["next_cursor"] is None

    cached_keys = [key async for key in non_auth_redis_client.scan_iter(match="non_auth:*")]
    assert len(cached_keys) == 2


async def test_decimal_and_datetime_round_trip_through_redis_cache(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    auth_headers: dict[str, str],
) -> None:
    """Verifies ``Decimal`` and UTC ``datetime`` columns serialize identically on cold and warm reads.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        auth_headers: Authenticated Bearer token headers.
    """
    trade_ts = datetime(2026, 3, 5, 14, 30, 0, tzinfo=UTC)
    seeded = await seed_trade_graph(
        db_connection,
        direction="BUY",
        price=Decimal("123.45"),
        created_at=trade_ts,
    )

    params = {"select_cols": ["id", "price", "created_at"], "limit": 5}
    cold_resp = await async_client.get(
        "/v1/get_records/oltp.trades",
        params=params,
        headers=auth_headers,
    )
    warm_resp = await async_client.get(
        "/v1/get_records/oltp.trades",
        params=params,
        headers=auth_headers,
    )

    assert cold_resp.status_code == 200
    assert warm_resp.status_code == 200

    cold_row = cold_resp.json()["data"][0]
    warm_row = warm_resp.json()["data"][0]
    assert cold_row["id"] == seeded["trade"]["id"] == warm_row["id"]
    assert Decimal(str(cold_row["price"])) == Decimal("123.45")
    assert Decimal(str(warm_row["price"])) == Decimal("123.45")
    assert datetime.fromisoformat(cold_row["created_at"]) == trade_ts
    assert datetime.fromisoformat(warm_row["created_at"]) == trade_ts


# ---------------------------------------------------------------------------
# Enriched Multi-Table Joins + Redis Read-Through
# ---------------------------------------------------------------------------


async def test_get_trades_enriched_joins_filters_and_caches_in_redis(
    db_connection: AsyncConnection,
    reflected_oltp_metadata: MetaData,
    non_auth_redis_client: aioredis.Redis,
) -> None:
    """Verifies 3-table enriched trade join applies filters and serves warm hits from Redis.

    Args:
        db_connection: Active connection to the test PostgreSQL database.
        reflected_oltp_metadata: Live reflected ``oltp`` schema metadata.
        non_auth_redis_client: Redis client bound to DB 1 (non-auth cache).
    """
    buy_graph = await seed_trade_graph(db_connection, direction="BUY", price=Decimal("50.00"))
    await seed_trade_graph(db_connection, direction="SELL", price=Decimal("60.00"))

    service = QueryService(
        connection=db_connection,
        metadata=reflected_oltp_metadata,
        redis_client=non_auth_redis_client,
    )

    cold_rows = await service.get_trades_enriched(
        trades_to_select_cols=["id", "direction", "created_at"],
        products_to_select_cols=["name"],
        counterparty_to_select_cols=["country"],
        direction_filter_values=["BUY"],
        limit=10,
    )
    assert len(cold_rows) == 1
    assert cold_rows[0]["trades_id"] == buy_graph["trade"]["id"]
    assert cold_rows[0]["products_name"] == buy_graph["product"]["name"]
    assert cold_rows[0]["counterparties_country"] == buy_graph["counterparty"]["country"]

    # Mutate joined product in PostgreSQL; second call should return cached value from Redis.
    await db_connection.execute(
        text("UPDATE oltp.products SET name = 'Mutated_Product' WHERE id = :id"),
        {"id": buy_graph["product"]["id"]},
    )
    await db_connection.commit()

    warm_rows = await service.get_trades_enriched(
        trades_to_select_cols=["id", "direction", "created_at"],
        products_to_select_cols=["name"],
        counterparty_to_select_cols=["country"],
        direction_filter_values=["BUY"],
        limit=10,
    )
    assert warm_rows[0]["products_name"] == buy_graph["product"]["name"]


async def test_get_deliveries_enriched_joins_four_tables_and_caches_in_redis(
    db_connection: AsyncConnection,
    reflected_oltp_metadata: MetaData,
    non_auth_redis_client: aioredis.Redis,
) -> None:
    """Verifies 4-table enriched delivery join filters by status and populates Redis DB 1.

    Args:
        db_connection: Active connection to the test PostgreSQL database.
        reflected_oltp_metadata: Live reflected ``oltp`` schema metadata.
        non_auth_redis_client: Redis client bound to DB 1 (non-auth cache).
    """
    delivered = await seed_delivery_graph(
        db_connection,
        status="DELIVERED",
        delivery_date="2026-03-10",
    )
    await seed_delivery_graph(
        db_connection,
        status="IN_TRANSIT",
        delivery_date="2026-03-11",
    )

    service = QueryService(
        connection=db_connection,
        metadata=reflected_oltp_metadata,
        redis_client=non_auth_redis_client,
    )

    rows = await service.get_deliveries_enriched(
        deliveries_to_select_cols=["id", "status", "created_at"],
        trades_to_select_cols=["direction"],
        locations_to_select_cols=["city"],
        shipments_to_select_cols=["carrier"],
        status_filter_values=["DELIVERED"],
        delivery_date_filter_values=["2026-03-10"],
        limit=10,
    )

    assert len(rows) == 1
    assert rows[0]["deliveries_id"] == delivered["delivery"]["id"]
    assert rows[0]["trades_direction"] == delivered["trade"]["direction"]
    assert rows[0]["locations_city"] == delivered["location"]["city"]
    assert rows[0]["shipments_carrier"] == delivered["shipment"]["carrier"]

    cached_keys = [key async for key in non_auth_redis_client.scan_iter(match="non_auth:*")]
    assert len(cached_keys) == 1


# ---------------------------------------------------------------------------
# CRUD Persistence & PostgreSQL Constraint Enforcement
# ---------------------------------------------------------------------------


async def test_create_update_delete_lifecycle_persists_to_postgres(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    auth_headers: dict[str, str],
) -> None:
    """Verifies ``POST``, ``PUT``, and ``DELETE`` endpoints persist changes in PostgreSQL.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        auth_headers: Authenticated Bearer token headers.
    """
    # CREATE
    create_resp = await async_client.post(
        "/v1/create_records/oltp.products",
        json={
            "records": [
                {"name": "Solar", "category": "Renewable"},
                {"name": "Wind", "category": "Renewable"},
            ]
        },
        headers=auth_headers,
    )
    assert create_resp.status_code == 201
    create_body = create_resp.json()
    assert create_body["metadata"] == {"inserted_count": 2}
    created_id = create_body["data"][0]["id"]

    # UPDATE
    update_resp = await async_client.put(
        f"/v1/update_records/oltp.products/{created_id}",
        json={"record": {"name": "Solar_Updated"}},
        headers=auth_headers,
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["metadata"] == {"updated_count": 1}
    assert update_resp.json()["data"]["name"] == "Solar_Updated"

    db_row = (
        (
            await db_connection.execute(
                text("SELECT name FROM oltp.products WHERE id = :id"),
                {"id": created_id},
            )
        )
        .mappings()
        .one()
    )
    assert db_row["name"] == "Solar_Updated"

    # DELETE
    delete_resp = await async_client.delete(
        f"/v1/delete_records/oltp.products/{created_id}",
        headers=auth_headers,
    )
    assert delete_resp.status_code == 200
    assert delete_resp.json()["metadata"] == {"deleted_count": 1}
    assert delete_resp.json()["data"]["id"] == created_id

    remaining = (
        await db_connection.execute(
            text("SELECT id FROM oltp.products WHERE id = :id"),
            {"id": created_id},
        )
    ).first()
    assert remaining is None


async def test_crud_constraint_and_missing_record_errors_against_postgres(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    auth_headers: dict[str, str],
) -> None:
    """Verifies missing IDs return 404 and FK violations roll back cleanly with 409.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        auth_headers: Authenticated Bearer token headers.
    """
    missing_update = await async_client.put(
        "/v1/update_records/oltp.products/999999",
        json={"record": {"name": "Ghost"}},
        headers=auth_headers,
    )
    missing_delete = await async_client.delete(
        "/v1/delete_records/oltp.products/999999",
        headers=auth_headers,
    )
    assert missing_update.status_code == 404
    assert missing_delete.status_code == 404

    # Deleting a product referenced by oltp.trades must trigger a FK 409 Conflict.
    trade_graph = await seed_trade_graph(db_connection)
    product_id = trade_graph["product"]["id"]

    fk_delete = await async_client.delete(
        f"/v1/delete_records/oltp.products/{product_id}",
        headers=auth_headers,
    )
    assert fk_delete.status_code == 409

    # Confirm the product row is still intact after rollback.
    still_exists = (
        await db_connection.execute(
            text("SELECT id FROM oltp.products WHERE id = :id"),
            {"id": product_id},
        )
    ).first()
    assert still_exists is not None
