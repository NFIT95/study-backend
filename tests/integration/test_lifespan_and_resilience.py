"""Module to store integration tests for app lifespan management, health checks, and Redis fallback."""

import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.dependencies import get_non_auth_redis_cache_client
from study_backend.main import app
from study_backend.routers.v1.auth.queries import AuthQueryService
from study_backend.routers.v1.queries import QueryService
from tests.integration.seed import seed_product, seed_user


@pytest.fixture
async def unreachable_redis_client() -> AsyncIterator[aioredis.Redis]:
    """Provides a Redis client pointed at an unused localhost port to trigger real ``ConnectionError``.

    Yields:
        aioredis.Redis: Client configured with short timeouts against ``127.0.0.1:1``.
    """
    client = aioredis.Redis(
        host="127.0.0.1",
        port=1,
        db=0,
        socket_connect_timeout=0.2,
        socket_timeout=0.2,
    )
    try:
        yield client
    finally:
        await client.aclose()


@pytest.fixture
async def reflected_oltp_metadata(db_connection: AsyncConnection) -> MetaData:
    """Reflects the live migrated ``oltp`` schema into an isolated ``MetaData`` registry.

    Args:
        db_connection: Active connection to the migrated test database.

    Returns:
        MetaData: ``MetaData`` populated with all tables in schema ``oltp``.
    """
    metadata = MetaData()
    await db_connection.run_sync(metadata.reflect, schema="oltp")
    return metadata


# ---------------------------------------------------------------------------
# Lifespan & Health Checks
# ---------------------------------------------------------------------------


async def test_app_lifespan_starts_and_tears_down_cleanly_across_cycles(
    integration_app_env: None,  # noqa: ARG001
) -> None:
    """Verifies the FastAPI lifespan initializes live clients and supports clean restart."""
    for _ in range(2):
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
            ) as client:
                response = await client.get("/health")
                assert response.status_code == 200


async def test_health_endpoint_returns_ok_with_live_postgres_and_redis(
    async_client: httpx.AsyncClient,
) -> None:
    """Verifies ``GET /health`` succeeds against live PostgreSQL and mTLS Redis.

    Args:
        async_client: Live ASGI HTTP client backed by Docker Compose services.
    """
    response = await async_client.get("/health")

    assert response.status_code == 200


# ---------------------------------------------------------------------------
# Resilience: Redis Outage Fallback to PostgreSQL
# ---------------------------------------------------------------------------


async def test_query_service_falls_back_to_postgres_when_redis_is_unreachable(
    db_connection: AsyncConnection,
    reflected_oltp_metadata: MetaData,
    unreachable_redis_client: aioredis.Redis,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies ``QueryService`` serves rows from PostgreSQL when Redis raises ``ConnectionError``.

    Args:
        db_connection: Active connection to the test PostgreSQL database.
        reflected_oltp_metadata: Live reflected ``oltp`` schema metadata.
        unreachable_redis_client: Redis client pointed at an unreachable port.
        caplog: Pytest fixture used to capture warning logs.
    """
    t1 = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    seeded = await seed_product(db_connection, name="LNG", category="Energy", created_at=t1)
    service = QueryService(
        connection=db_connection,
        metadata=reflected_oltp_metadata,
        redis_client=unreachable_redis_client,
    )

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.queries_utils"):
        records = await service.get_all_records_from_one_table(
            table_name="oltp.products",
            select_cols=["id", "name", "category", "created_at"],
            limit=10,
        )

    assert len(records) == 1
    assert records[0]["id"] == seeded["id"]
    assert records[0]["name"] == "LNG"
    assert any("Redis cache read failed, falling back to DB:" in msg for msg in caplog.messages)
    assert any("Redis cache write failed, ignoring:" in msg for msg in caplog.messages)


async def test_auth_query_service_falls_back_to_postgres_when_redis_is_unreachable(
    db_connection: AsyncConnection,
    unreachable_redis_client: aioredis.Redis,
) -> None:
    """Verifies ``AuthQueryService`` resolves users by username and UUID during a Redis outage.

    Args:
        db_connection: Active connection to the test PostgreSQL database.
        unreachable_redis_client: Redis client pointed at an unreachable port.
    """
    seeded_user = await seed_user(
        db_connection,
        username="resilient_alice",
        password="ValidPassword123!",
        is_active=True,
    )
    auth_service = AuthQueryService(
        connection=db_connection,
        redis_client=unreachable_redis_client,
    )

    by_username = await auth_service.get_user_by_username(username="resilient_alice")
    by_uuid = await auth_service.get_user_by_uuid(user_uuid=seeded_user["user_uuid"])

    assert by_username is not None
    assert by_username.username == "resilient_alice"
    assert by_username.user_uuid == seeded_user["user_uuid"]
    assert by_uuid is not None
    assert by_uuid.user_uuid == seeded_user["user_uuid"]


async def test_http_read_endpoint_serves_from_postgres_when_non_auth_redis_fails(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    unreachable_redis_client: aioredis.Redis,
) -> None:
    """Verifies an authenticated GET request returns 200 from PostgreSQL when non-auth Redis is down.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        unreachable_redis_client: Redis client pointed at an unreachable port.
    """
    await seed_user(
        db_connection,
        username="fallback_reader",
        password="ValidPassword123!",
        is_active=True,
    )
    seeded_product = await seed_product(db_connection, name="Carbon", category="Emissions")

    login_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "fallback_reader", "password": "ValidPassword123!"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]

    async def _broken_non_auth_redis() -> aioredis.Redis:
        return unreachable_redis_client

    app.dependency_overrides[get_non_auth_redis_cache_client] = _broken_non_auth_redis
    try:
        response = await async_client.get(
            "/v1/get_records/oltp.products",
            params={"select_cols": ["id", "name", "created_at"], "limit": 10},
            headers={"Authorization": f"Bearer {token}"},
        )
    finally:
        app.dependency_overrides.pop(get_non_auth_redis_cache_client, None)

    assert response.status_code == 200
    body = response.json()
    assert len(body["data"]) == 1
    assert body["data"][0]["id"] == seeded_product["id"]
    assert body["data"][0]["name"] == "Carbon"
