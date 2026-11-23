"""Module to store API dependencies!"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated

import redis.asyncio as redis
from fastapi import Depends, FastAPI, Header, HTTPException, status
from redis.asyncio import Redis
from redis.exceptions import RedisError
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from study_backend.configs import metadata, settings
from study_backend.database.engine import DbEngine
from study_backend.database.queries import QueryService

db_engine: DbEngine = DbEngine()
limiter: Limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["1000/day", "100/minute"],
    storage_uri=settings.redis_rate_limit_url,
    in_memory_fallback_enabled=True,
    key_prefix="study_backend:ratelimiter",
)

redis_cache_client: Redis = redis.from_url(
    settings.redis_cache_url, encoding="utf-8", decode_responses=True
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
            await redis_cache_client.aclose()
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


async def get_query_service(
    connection: Annotated[AsyncConnection, Depends(get_db_connection)],
) -> QueryService:
    """Injects the active connection, redis cache client, and global metadata."""
    return QueryService(connection=connection, redis_client=redis_cache_client, metadata=metadata)


def get_query_cursor_from_header(
    last_event_id: Annotated[
        str | None, Header(description="Used automatically by clients for SSE resumption")
    ] = None,
) -> datetime | None:
    """Parse the cursor header into a datetime object for the database query!"""
    if not last_event_id:
        return None

    try:
        return datetime.fromisoformat(last_event_id)
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Last-Event-ID format. Expected ISO 8601 timestamp.",
        ) from e
