"""Module to store API endpoint dependencies!"""

import logging
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.database.registry import metadata
from study_backend.dependencies import get_db_connection, get_non_auth_redis_cache_client
from study_backend.routers.v1.queries import QueryService

logger = logging.getLogger(__name__)


async def get_query_service(
    connection: Annotated[AsyncConnection, Depends(get_db_connection)],
    non_auth_redis_cache_client: Annotated[Redis, Depends(get_non_auth_redis_cache_client)],
) -> QueryService:
    """Provides a ``QueryService`` instance with injected dependencies.

    Args:
        connection: Active asynchronous SQLAlchemy database connection
            provided by ``get_db_connection``.
        non_auth_redis_cache_client: Redis client used for general query
            caching, provided by ``get_non_auth_redis_cache_client``.

    Returns:
        QueryService: A ``QueryService`` instance configured with the database connection,
        Redis client, and global SQLAlchemy ``metadata``.
    """
    return QueryService(
        connection=connection, redis_client=non_auth_redis_cache_client, metadata=metadata
    )


def get_query_cursor_from_header(
    last_event_id: Annotated[
        str | None, Header(description="Used automatically by clients for SSE resumption")
    ] = None,
) -> datetime | None:
    """Parses the ``Last-Event-ID`` HTTP header into a ``datetime`` cursor.

    Args:
        last_event_id: Optional ISO 8601 timestamp string extracted from the
            ``Last-Event-ID`` header for Server-Sent Events (SSE) resumption.

    Returns:
        datetime | None: A parsed ``datetime`` object if ``last_event_id`` is provided, or
        ``None`` if the header is omitted or empty.

    Raises:
        HTTPException: With status ``400 Bad Request`` if ``last_event_id`` is
            not a valid ISO 8601 timestamp.
    """
    if not last_event_id:
        return None

    try:
        return datetime.fromisoformat(last_event_id)
    except ValueError as e:
        logger.warning("Invalid Last-Event-ID header '%s': %s", last_event_id, e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Last-Event-ID format. Expected ISO 8601 timestamp.",
        ) from e
