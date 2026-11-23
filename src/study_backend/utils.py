"""Module to store utils functions!"""

import asyncio

from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine

from study_backend.dependencies import (
    auth_redis_cache_client,
    db_engine,
    non_auth_redis_cache_client,
)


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


async def check_redis() -> str:
    """Check if the redis cache server is reachable!

    Returns:
        str: "connected" if the redis server is reachable, "disconnected" otherwise.
    """
    if auth_redis_cache_client is None:
        return "auth redis cache server disconnected"

    try:
        async with asyncio.timeout(5):
            await auth_redis_cache_client.ping()
        return "connected"
    except (TimeoutError, RedisError, OSError, RuntimeError):
        return "auth redis cache server disconnected"

    if non_auth_redis_cache_client is None:
        return "non-auth redis cache server disconnected"

    try:
        async with asyncio.timeout(5):
            await non_auth_redis_cache_client.ping()
        return "connected"
    except (TimeoutError, RedisError, OSError, RuntimeError):
        return "non-auth redis cache server disconnected"
