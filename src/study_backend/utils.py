"""Module to store utils functions!"""

import asyncio
import logging

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from study_backend.dependencies import db_engine

logger = logging.getLogger(__name__)


async def check_postgres() -> str:
    """Checks whether the PostgreSQL database server is reachable.

    Executes a lightweight ``SELECT 1`` query against the active
    ``AsyncEngine`` with a 5-second timeout. Returns ``"disconnected"`` if the
    engine is uninitialized or if the check times out or fails.

    Returns:
        ``"connected"`` if the database responds within the timeout;
        ``"disconnected"`` otherwise.
    """
    engine: AsyncEngine | None = db_engine.async_db_engine
    if engine is None:
        return "disconnected"

    try:
        async with asyncio.timeout(5):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        return "connected"
    except (TimeoutError, SQLAlchemyError, OSError, RuntimeError) as e:
        logger.warning("PostgreSQL readiness check failed: %s", e)
        return "disconnected"


async def check_redis(
    auth_redis_cache_client: Redis | None,
    non_auth_redis_cache_client: Redis | None,
) -> str:
    """Checks whether both authentication and general Redis cache clients are reachable.

    Pings ``auth_redis_cache_client`` and ``non_auth_redis_cache_client``
    sequentially, each with a 2-second timeout.

    Args:
        auth_redis_cache_client: Active asynchronous Redis client used for
            authentication caching, or ``None`` if uninitialized.
        non_auth_redis_cache_client: Active asynchronous Redis client used for
            general query caching, or ``None`` if uninitialized.

    Returns:
        ``"connected"`` if both Redis instances respond within the timeout;
        ``"auth redis cache server disconnected"`` or
        ``"non-auth redis cache server disconnected"`` if the respective client
        is ``None`` or fails to respond; or ``"disconnected"`` otherwise.
    """
    auth_redis_server_status: str = "disconnected"
    non_auth_redis_server_status: str = "disconnected"

    if auth_redis_cache_client is None:
        return "auth redis cache server disconnected"

    try:
        async with asyncio.timeout(2):
            await auth_redis_cache_client.ping()
        auth_redis_server_status: str = "connected"
    except (TimeoutError, RedisError, OSError, RuntimeError) as e:
        logger.warning("Auth Redis readiness check failed: %s", e)
        return "auth redis cache server disconnected"

    if non_auth_redis_cache_client is None:
        return "non-auth redis cache server disconnected"

    try:
        async with asyncio.timeout(2):
            await non_auth_redis_cache_client.ping()
        non_auth_redis_server_status = "connected"
    except (TimeoutError, RedisError, OSError, RuntimeError) as e:
        logger.warning("Non-auth Redis readiness check failed: %s", e)
        return "non-auth redis cache server disconnected"

    if auth_redis_server_status != "connected" or non_auth_redis_server_status != "connected":
        return "disconnected"
    return "connected"
