"""Module to store API dependencies!"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import redis.asyncio as redis
from fastapi import FastAPI
from redis.asyncio import Redis
from redis.exceptions import RedisError
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from study_backend.configs import settings
from study_backend.database.engine import DbEngine

db_engine: DbEngine = DbEngine()
limiter: Limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["1000/day", "100/minute"],
    storage_uri=settings.rate_limit_redis_cache_url,
    in_memory_fallback_enabled=True,
    key_prefix="study_backend:ratelimiter",
)

auth_redis_cache_client: Redis = redis.from_url(
    settings.auth_redis_cache_url, encoding="utf-8", decode_responses=True
)
non_auth_redis_cache_client: Redis = redis.from_url(
    settings.non_auth_redis_cache_url, encoding="utf-8", decode_responses=True
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manages the startup and shutdown lifecycle of the FastAPI app.

    Args:
        app (FastAPI): The FastAPI application instance.

    Yields:
        None: This function does not yield any value, but it manages the lifespan of the app.
    """
    app.state.is_started = False
    db_engine.initialize_db_async_engine()
    app.state.is_started = True

    try:
        yield
    finally:
        app.state.is_started = False

        try:
            await db_engine.shut_db_async_engine_down()
        except (SQLAlchemyError, OSError, TimeoutError, RuntimeError):  # noqa: BLE001
            error_msg: str = "Error shutting down Postgresql engine!"
            logging.error(error_msg)

        try:
            await auth_redis_cache_client.aclose()
        except (RedisError, OSError, TimeoutError, RuntimeError):  # noqa: BLE001
            error_msg: str = "Error closing Redis client!"
            logging.error(error_msg)

        try:
            await non_auth_redis_cache_client.aclose()
        except (RedisError, OSError, TimeoutError, RuntimeError):  # noqa: BLE001
            error_msg: str = "Error closing Redis client!"
            logging.error(error_msg)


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
