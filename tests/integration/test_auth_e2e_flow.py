"""Module to store integration tests for end-to-end authentication and auth Redis caching."""

from uuid import UUID

import httpx
import pytest
from redis.asyncio import Redis as AsyncRedis

from study_backend.routers.v1.auth.utils import generate_cache_key

pytestmark = pytest.mark.integration


async def test_login_me_and_protected_route_with_auth_redis_caching(
    app_client: httpx.AsyncClient,
    admin_redis_clients: dict[int, AsyncRedis],
    seeded_active_user: tuple[str, str],
) -> None:
    """Verify real Argon2 login, JWT validation, auth DB 0 caching, and protected data access.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        admin_redis_clients: Admin Redis clients for inspecting auth Redis DB 0.
        seeded_active_user: Active user ``(username, password)`` credentials.
    """
    auth_redis = admin_redis_clients[0]
    username, password = seeded_active_user
    assert await auth_redis.dbsize() == 0

    # login against real postgres user row with argon2 verification
    login_resp = await app_client.post(
        "/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert login_resp.status_code == 200, login_resp.text
    token_payload = login_resp.json()
    assert token_payload["token_type"] == "bearer"
    access_token = token_payload["access_token"]

    # login caches user lookup by username in auth redis database
    username_cache_key = generate_cache_key("username", username)
    assert await auth_redis.exists(username_cache_key) == 1
    username_ttl = await auth_redis.ttl(username_cache_key)
    assert 0 < username_ttl <= 180

    # fetch profile via /v1/auth/me using the issued token
    headers = {"Authorization": f"Bearer {access_token}"}
    me_resp = await app_client.get("/v1/auth/me", headers=headers)
    assert me_resp.status_code == 200, me_resp.text
    me_body = me_resp.json()
    assert me_body["username"] == username
    assert me_body["is_active"] is True
    user_uuid = UUID(me_body["user_uuid"])

    # protected lookup caches user by user_uuid in auth redis database
    uuid_cache_key = generate_cache_key("user_uuid", user_uuid)
    assert await auth_redis.exists(uuid_cache_key) == 1
    uuid_ttl = await auth_redis.ttl(uuid_cache_key)
    assert 0 < uuid_ttl <= 180

    # access a protected data endpoint using the same bearer token
    data_resp = await app_client.get(
        "/v1/get_records/oltp.commodities",
        headers=headers,
        params={"select_cols": ["id", "name", "created_at"]},
    )
    assert data_resp.status_code == 200
    assert len(data_resp.json()["data"]) > 0
