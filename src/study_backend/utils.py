"""Module to store utils functions!"""

import asyncio

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from study_backend.dependencies import db_engine


async def check_postgres() -> str:
    """Check if the postgresql database server is reachable!

    Returns:
        str: "connected" if the database server is reachable, "disconnected" otherwise.
    """
    engine: AsyncEngine | None = db_engine.async_db_engine
    if engine is None:
        return "disconnected"

    try:
        async with asyncio.timeout(5):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        return "connected"
    except (TimeoutError, SQLAlchemyError, OSError, RuntimeError):
        return "disconnected"


async def check_redis(
    auth_redis_cache_client: Redis | None,
    non_auth_redis_cache_client: Redis | None,
) -> str:
    """Check if the redis cache server is reachable!

    Returns:
        str: "connected" if the redis server is reachable, "disconnected" otherwise.
    """
    auth_redis_server_status: str = "disconnected"
    non_auth_redis_server_status: str = "disconnected"

    if auth_redis_cache_client is None:
        return "auth redis cache server disconnected"

    try:
        async with asyncio.timeout(5):
            await auth_redis_cache_client.ping()
        auth_redis_server_status: str = "connected"
    except (TimeoutError, RedisError, OSError, RuntimeError):
        return "auth redis cache server disconnected"

    if non_auth_redis_cache_client is None:
        return "non-auth redis cache server disconnected"

    try:
        async with asyncio.timeout(5):
            await non_auth_redis_cache_client.ping()
        non_auth_redis_server_status = "connected"
    except (TimeoutError, RedisError, OSError, RuntimeError):
        return "non-auth redis cache server disconnected"

    if auth_redis_server_status != "connected" or non_auth_redis_server_status != "connected":
        return "disconnected"
    return "connected"
