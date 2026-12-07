"""Module to store integration tests verifying key isolation across the three Redis databases."""

import httpx
import pytest
from redis.asyncio import Redis as AsyncRedis

pytestmark = pytest.mark.integration


async def test_auth_non_auth_and_rate_limit_keys_stay_isolated_in_dedicated_redis_dbs(
    app_client: httpx.AsyncClient,
    admin_redis_clients: dict[int, AsyncRedis],
    seeded_active_user: tuple[str, str],
) -> None:
    """Verify DB 0 (auth), DB 1 (non-auth), and DB 2 (rate-limit) have zero cross-DB leakage.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        admin_redis_clients: Admin Redis clients for inspecting and flushing all three DBs.
        seeded_active_user: Active user ``(username, password)`` credentials.
    """
    auth_redis = admin_redis_clients[0]
    non_auth_redis = admin_redis_clients[1]
    rate_limit_redis = admin_redis_clients[2]

    assert await auth_redis.dbsize() == 0
    assert await non_auth_redis.dbsize() == 0
    assert await rate_limit_redis.dbsize() == 0

    # exercise auth, profile, single-table read, and enriched read endpoints
    username, password = seeded_active_user
    login_resp = await app_client.post(
        "/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert login_resp.status_code == 200
    headers = {"Authorization": f"Bearer {login_resp.json()['access_token']}"}

    me_resp = await app_client.get("/v1/auth/me", headers=headers)
    assert me_resp.status_code == 200

    products_resp = await app_client.get(
        "/v1/get_records/oltp.products",
        headers=headers,
        params={"select_cols": ["id", "name", "created_at"]},
    )
    assert products_resp.status_code == 200

    enriched_resp = await app_client.get(
        "/v1/get_trades_records_enriched",
        headers=headers,
        params={
            "trades_to_select_cols": ["id", "direction", "created_at"],
            "products_to_select_cols": ["name"],
            "counterparty_to_select_cols": ["name"],
        },
    )
    assert enriched_resp.status_code == 200

    auth_keys = [key.decode("utf-8") for key in await auth_redis.keys("*")]
    non_auth_keys = [key.decode("utf-8") for key in await non_auth_redis.keys("*")]
    rate_limit_keys = [key.decode("utf-8") for key in await rate_limit_redis.keys("*")]

    # verify every database is populated exclusively with its own namespace
    assert auth_keys
    assert all(key.startswith("auth:study_backend:") for key in auth_keys)

    assert non_auth_keys
    assert all(key.startswith("non_auth:study_backend:") for key in non_auth_keys)

    assert rate_limit_keys
    assert all("study_backend:ratelimiter" in key for key in rate_limit_keys)

    # flushing non-auth cache must not affect auth or rate-limit databases
    auth_count_before = len(auth_keys)
    rl_count_before = len(rate_limit_keys)

    await non_auth_redis.flushdb()

    assert await non_auth_redis.dbsize() == 0
    assert await auth_redis.dbsize() == auth_count_before
    assert await rate_limit_redis.dbsize() == rl_count_before
