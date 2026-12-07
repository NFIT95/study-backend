"""Module to store integration tests for end-to-end authentication and dual-Redis DB isolation."""

import httpx
import pytest
import redis.asyncio as aioredis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.seed import seed_product, seed_user


async def _scan_keys(client: aioredis.Redis) -> set[bytes]:
    """Collects all keys present in the given Redis logical database via ``SCAN``.

    Args:
        client: Active asynchronous Redis client bound to a specific DB index.

    Returns:
        set[bytes]: All keys currently stored in that logical database.
    """
    return {key async for key in client.scan_iter(match="*")}


# ---------------------------------------------------------------------------
# End-to-End Authentication Flow
# ---------------------------------------------------------------------------


async def test_login_and_me_end_to_end_populates_auth_redis_only(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    auth_redis_client: aioredis.Redis,
    non_auth_redis_client: aioredis.Redis,
) -> None:
    """Verifies login and ``/me`` issue a valid JWT and cache only in auth Redis (DB 0).

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        auth_redis_client: Redis client bound to DB 0 (auth cache).
        non_auth_redis_client: Redis client bound to DB 1 (non-auth cache).
    """
    seeded = await seed_user(
        db_connection,
        username="alice_auth",
        password="StrongPassword123!",
        is_active=True,
    )

    login_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "alice_auth", "password": "StrongPassword123!"},
    )

    assert login_resp.status_code == 200
    assert login_resp.headers["cache-control"] == "no-store"
    assert login_resp.headers["pragma"] == "no-cache"
    token_body = login_resp.json()
    assert token_body["token_type"] == "bearer"
    assert token_body["access_token"]

    me_resp = await async_client.get(
        "/v1/auth/me",
        headers={"Authorization": f"Bearer {token_body['access_token']}"},
    )

    assert me_resp.status_code == 200
    assert me_resp.headers["cache-control"] == "private, no-store"
    me_body = me_resp.json()
    assert me_body["username"] == "alice_auth"
    assert me_body["user_uuid"] == str(seeded["user_uuid"])
    assert me_body["is_active"] is True

    auth_keys = await _scan_keys(auth_redis_client)
    non_auth_keys = await _scan_keys(non_auth_redis_client)
    assert len(auth_keys) >= 2
    assert non_auth_keys == set()


async def test_login_rejects_wrong_password_and_unknown_user_with_401(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
) -> None:
    """Verifies invalid credentials return ``401 Unauthorized`` with Bearer challenge.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
    """
    await seed_user(
        db_connection,
        username="bob_auth",
        password="CorrectPassword123!",
        is_active=True,
    )

    wrong_pw_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "bob_auth", "password": "WrongPassword999!"},
    )
    unknown_user_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "ghost_user", "password": "AnyPassword123!"},
    )

    for resp in (wrong_pw_resp, unknown_user_resp):
        assert resp.status_code == 401
        assert resp.headers["www-authenticate"] == "Bearer"
        assert resp.json()["detail"] == "Incorrect username or password"


async def test_login_rejects_inactive_user_with_403(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
) -> None:
    """Verifies an inactive account is rejected with ``403 Forbidden`` even with valid password.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
    """
    await seed_user(
        db_connection,
        username="disabled_alice",
        password="ValidPassword123!",
        is_active=False,
    )

    resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "disabled_alice", "password": "ValidPassword123!"},
    )

    assert resp.status_code == 403
    assert resp.json()["detail"] == "Inactive user"


async def test_me_serves_cached_user_from_auth_redis_and_rejects_after_eviction(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    auth_redis_client: aioredis.Redis,
) -> None:
    """Verifies ``/me`` serves from auth Redis (DB 0) and falls back to PostgreSQL after flush.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        auth_redis_client: Redis client bound to DB 0 (auth cache).
    """
    seeded = await seed_user(
        db_connection,
        username="cached_carol",
        password="ValidPassword123!",
        is_active=True,
    )

    login_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "cached_carol", "password": "ValidPassword123!"},
    )
    assert login_resp.status_code == 200
    headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    # First /me call populates the UUID lookup in auth Redis (DB 0).
    first_me = await async_client.get("/v1/auth/me", headers=headers)
    assert first_me.status_code == 200

    # Delete user from PostgreSQL; warm auth Redis hit should still succeed.
    await db_connection.execute(
        text("DELETE FROM oltp.users WHERE user_uuid = :user_uuid"),
        {"user_uuid": seeded["user_uuid"]},
    )
    await db_connection.commit()

    cached_me = await async_client.get("/v1/auth/me", headers=headers)
    assert cached_me.status_code == 200
    assert cached_me.json()["username"] == "cached_carol"

    # Evict auth Redis; next /me call hits PostgreSQL and returns 401.
    await auth_redis_client.flushdb()

    evicted_me = await async_client.get("/v1/auth/me", headers=headers)
    assert evicted_me.status_code == 401


async def test_protected_endpoint_rejects_missing_and_invalid_tokens(
    async_client: httpx.AsyncClient,
) -> None:
    """Verifies protected auth endpoints reject unauthenticated and malformed bearer tokens.

    Args:
        async_client: Live ASGI HTTP client.
    """
    no_header_resp = await async_client.get("/v1/auth/me")
    bad_token_resp = await async_client.get(
        "/v1/auth/me",
        headers={"Authorization": "Bearer not.a.valid.jwt"},
    )

    assert no_header_resp.status_code == 401
    assert bad_token_resp.status_code == 401


# ---------------------------------------------------------------------------
# Dual-Redis Isolation (DB 0 Auth vs. DB 1 Non-Auth)
# ---------------------------------------------------------------------------


async def test_auth_and_non_auth_redis_dbs_remain_strictly_isolated(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
    auth_redis_client: aioredis.Redis,
    non_auth_redis_client: aioredis.Redis,
) -> None:
    """Verifies auth keys live solely in DB 0 and query cache keys live solely in DB 1.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.
        auth_redis_client: Redis client bound to DB 0 (auth cache).
        non_auth_redis_client: Redis client bound to DB 1 (non-auth cache).
    """
    await seed_user(
        db_connection,
        username="iso_user",
        password="ValidPassword123!",
        is_active=True,
    )
    await seed_product(
        db_connection, commodity_id=1, default_unit_id=1, name="Carbon", category="Emissions"
    )

    login_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "iso_user", "password": "ValidPassword123!"},
    )
    assert login_resp.status_code == 200
    headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    me_resp = await async_client.get("/v1/auth/me", headers=headers)
    assert me_resp.status_code == 200

    records_resp = await async_client.get(
        "/v1/get_records/oltp.products",
        params={"select_cols": ["id", "name", "created_at"], "limit": 10},
        headers=headers,
    )
    assert records_resp.status_code == 200

    auth_keys = await _scan_keys(auth_redis_client)
    non_auth_keys = await _scan_keys(non_auth_redis_client)

    assert len(auth_keys) >= 2
    assert len(non_auth_keys) == 1
    assert auth_keys.isdisjoint(non_auth_keys)
    assert all(key.startswith(b"non_auth:") for key in non_auth_keys)
    assert all(not key.startswith(b"non_auth:") for key in auth_keys)

    # Flushing non-auth cache (DB 1) must not disturb auth cache (DB 0).
    await non_auth_redis_client.flushdb()
    assert await _scan_keys(non_auth_redis_client) == set()
    assert await _scan_keys(auth_redis_client) == auth_keys
