"""Module to store API endpoint dependencies!"""

from datetime import datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.database.registry import metadata
from study_backend.dependencies import get_db_connection, get_non_auth_redis_cache_client
from study_backend.routers.v1.queries import QueryService


async def get_query_service(
    connection: Annotated[AsyncConnection, Depends(get_db_connection)],
    non_auth_redis_cache_client: Annotated[Redis, Depends(get_non_auth_redis_cache_client)],
) -> QueryService:
    """Injects the active connection, redis cache client, and global metadata."""
    return QueryService(
        connection=connection, redis_client=non_auth_redis_cache_client, metadata=metadata
    )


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
