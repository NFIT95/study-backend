"""Module to store API dependencies!"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated

import redis.asyncio as redis
from fastapi import Depends, FastAPI, Header, HTTPException, status
from redis.asyncio import Redis
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.configs import metadata, settings
from study_backend.database.engine import DbEngine
from study_backend.database.queries import QueryService

db_engine = DbEngine()
limiter: Limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["1000/day", "100/minute"],
    storage_uri=settings.redis_rate_limit_url,
)

redis_cache_client: Redis = redis.from_url(
    settings.redis_cache_url, encoding="utf-8", decode_responses=True
)


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ARG001
    """Manages the startup and shutdown lifecycle of the FastAPI app."""
    db_engine.initialize_db_async_engine()
    yield
    await db_engine.shut_db_async_engine_down()
    await redis_cache_client.aclose()


async def get_db_connection() -> AsyncGenerator[AsyncConnection]:
    """Yields a database connection for the lifetime of a single request."""
    if db_engine.async_db_engine is None:
        error_msg: str = "Database engine is not initialized"
        raise RuntimeError(error_msg)

    async with db_engine.async_db_engine.connect() as conn:
        yield conn


async def get_redis_client() -> Redis:
    """Return the Redis cache client!"""
    return redis_cache_client


async def get_query_service(
    redis_client: Redis = Depends(get_redis_client),
    connection: AsyncConnection = Depends(get_db_connection),
) -> QueryService:
    """Injects the active connection, redis cache client, and global metadata."""
    return QueryService(connection=connection, redis_client=redis_client, metadata=metadata)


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
