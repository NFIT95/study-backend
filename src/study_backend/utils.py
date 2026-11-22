"""Module to store utils functions!"""

import asyncio
from collections.abc import AsyncGenerator

from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from study_backend.dependencies import db_engine, redis_cache_client


async def get_db_connection() -> AsyncGenerator[AsyncConnection]:
    """Yields a database connection for the lifetime of a single request!

    Raises:
        RuntimeError: If the database engine is not initialized.

    Yields:
        AsyncConnection: An asynchronous database connection.
    """
    engine: AsyncEngine | None = db_engine.async_db_engine
    if engine is None:
        error_msg: str = "Database engine is not initialized"
        raise RuntimeError(error_msg)

    async with engine.connect() as conn:
        yield conn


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
    if redis_cache_client is None:
        return "disconnected"

    try:
        async with asyncio.timeout(5):
            await redis_cache_client.ping()
        return "connected"
    except (TimeoutError, RedisError, OSError, RuntimeError, AttributeError):
        return "disconnected"
