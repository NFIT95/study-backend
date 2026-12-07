"""Module to store integration tests for FastAPI lifespan startup, shutdown, and readiness."""

import socket

import httpx
import pytest
from redis.asyncio import Redis as AsyncRedis

from study_backend.dependencies import db_engine, lifespan
from study_backend.main import app

pytestmark = pytest.mark.integration


def _get_unused_localhost_port() -> int:
    """Allocate and release an ephemeral localhost port guaranteed to refuse connections.

    Returns:
        int: Closed TCP port number on ``127.0.0.1``.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.mark.usefixtures("integration_config", "migrated_and_seeded_db")
async def test_lifespan_startup_health_probes_and_graceful_shutdown() -> None:
    """Verify ``lifespan`` boots Postgres and Redis, serves healthy probes, and tears down cleanly."""
    async with lifespan(app):
        assert app.state.is_started is True
        assert db_engine.async_db_engine is not None
        assert app.state.auth_redis_cache_client is not None
        assert app.state.non_auth_redis_cache_client is not None

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            live_resp = await client.get("/health/live")
            assert live_resp.status_code == 200
            assert live_resp.json() == {"status": "alive"}

            ready_resp = await client.get("/health/ready")
            assert ready_resp.status_code == 200
            assert ready_resp.json() == {
                "status": "ready",
                "database": "connected",
                "redis": "connected",
            }

    assert app.state.is_started is False


async def test_readiness_returns_200_degraded_when_redis_is_unreachable_while_liveness_stays_200(
    app_client: httpx.AsyncClient,
) -> None:
    """Verify ``/health/ready`` reports 200 degraded when Redis is down while ``/health/live`` stays 200.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
    """
    closed_port = _get_unused_localhost_port()
    broken_redis = AsyncRedis.from_url(
        f"redis://127.0.0.1:{closed_port}/1",
        socket_connect_timeout=0.5,
        socket_timeout=0.5,
    )
    original_client = app.state.non_auth_redis_cache_client
    app.state.non_auth_redis_cache_client = broken_redis
    try:
        live_resp = await app_client.get("/health/live")
        assert live_resp.status_code == 200
        assert live_resp.json() == {"status": "alive"}

        ready_resp = await app_client.get("/health/ready")
        assert ready_resp.status_code == 200
        assert ready_resp.json() == {
            "status": "degraded",
            "database": "connected",
            "redis": "non-auth redis cache server disconnected",
        }
    finally:
        app.state.non_auth_redis_cache_client = original_client
        await broken_redis.aclose()


async def test_readiness_returns_503_when_postgres_is_unreachable_while_liveness_stays_200(
    app_client: httpx.AsyncClient,
) -> None:
    """Verify ``/health/ready`` returns 503 when PostgreSQL is unavailable while ``/health/live`` stays 200.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
    """
    original_engine = db_engine.async_db_engine
    db_engine.async_db_engine = None
    try:
        live_resp = await app_client.get("/health/live")
        assert live_resp.status_code == 200
        assert live_resp.json() == {"status": "alive"}

        ready_resp = await app_client.get("/health/ready")
        assert ready_resp.status_code == 503
        assert ready_resp.json() == {
            "status": "not_ready",
            "database": "disconnected",
            "redis": "connected",
        }
    finally:
        db_engine.async_db_engine = original_engine
