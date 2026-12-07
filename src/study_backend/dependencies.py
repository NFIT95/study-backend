"""Module to store API dependencies!"""

import logging
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from redis.asyncio import Redis
from redis.exceptions import RedisError
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from study_backend.database.engine import DbEngine
from study_backend.settings import settings

db_engine: DbEngine = DbEngine()

rate_limit_storage_options: dict[str, Any] = {
    "socket_connect_timeout": 1,
    "socket_timeout": 1,
    **settings.redis_tls_kwargs(settings.rate_limit_redis_cache_url),
}

limiter: Limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["1000/day", "100/minute"],
    storage_uri=settings.rate_limit_redis_cache_url,
    in_memory_fallback_enabled=True,
    storage_options=rate_limit_storage_options,
    key_prefix="study_backend:ratelimiter",
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manages startup and graceful shutdown of the FastAPI application's resources.

    On startup, initializes the asynchronous PostgreSQL database engine and
    attaches TLS-configured Redis clients for authentication and general query
    caching to ``app.state``, marking ``app.state.is_started`` as ``True`` once
    ready. On shutdown, marks the application as not started and closes the
    database connection pool and both Redis clients, logging any teardown
    errors without interrupting cleanup of remaining resources.

    Args:
        app: The FastAPI application instance whose ``state`` stores the
            readiness flag and Redis client instances.

    Yields:
        Control back to FastAPI while the application serves requests.
    """
    app.state.is_started = False
    db_engine.initialize_db_async_engine()
    app.state.auth_redis_cache_client = Redis.from_url(
        settings.auth_redis_cache_url,
        decode_responses=False,
        socket_connect_timeout=5,
        socket_timeout=5,
        **settings.redis_tls_kwargs(settings.auth_redis_cache_url),
    )
    app.state.non_auth_redis_cache_client = Redis.from_url(
        settings.non_auth_redis_cache_url,
        decode_responses=False,
        socket_connect_timeout=5,
        socket_timeout=5,
        **settings.redis_tls_kwargs(settings.non_auth_redis_cache_url),
    )
    app.state.is_started = True

    try:
        yield
    finally:
        app.state.is_started = False

        try:
            await db_engine.shut_db_async_engine_down()
        except (SQLAlchemyError, OSError, TimeoutError, RuntimeError):
            logger.exception("Error shutting down Postgresql engine!")

        try:
            await app.state.auth_redis_cache_client.aclose()
        except (RedisError, OSError, TimeoutError, RuntimeError):
            logger.exception("Error closing Redis auth client!")

        try:
            await app.state.non_auth_redis_cache_client.aclose()
        except (RedisError, OSError, TimeoutError, RuntimeError):
            logger.exception("Error closing Redis non-auth client!")


def get_non_auth_redis_cache_client(request: Request) -> Redis:
    """Returns the non-auth Redis client initialized in lifespan."""
    return request.app.state.non_auth_redis_cache_client


def get_auth_redis_cache_client(request: Request) -> Redis:
    """Returns the auth Redis client initialized in lifespan."""
    return request.app.state.auth_redis_cache_client


async def get_db_connection() -> AsyncGenerator[AsyncConnection]:
    """Yields a database connection for the lifetime of a single request!

    Raises:
        RuntimeError: If the database engine is not initialized.

    Yields:
        An asynchronous database connection.
    """
    engine: AsyncEngine | None = db_engine.async_db_engine
    if engine is None:
        error_msg: str = "Database engine is not initialized"
        raise RuntimeError(error_msg)

    async with engine.connect() as conn:
        yield conn
