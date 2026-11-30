"""Module to store utils focused on API queries to the Postgresql db!"""

import hashlib
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import orjson
from redis.asyncio import Redis
from redis.exceptions import RedisError


def generate_cache_key(
    select_cols: list[str], limit: int, cursor: datetime | None, table_name: str
) -> str:
    """Generate a unique cache key for the query based on selected columns, limit, cursor, and table name.

    Args:
        select_cols (list[str]): The list of columns to select from the table.
        limit (int): The maximum number of records to retrieve.
        cursor (datetime | None): The cursor for pagination, if any.
        table_name (str): The name of the database table.

    Returns:
        str: A unique cache key for the query.
    """
    sorted_cols: str = ",".join(sorted(select_cols))

    if cursor is None:
        cursor_str = "none"
    elif cursor.tzinfo is None:
        cursor_str = cursor.replace(tzinfo=UTC).isoformat()
    else:
        cursor_str = cursor.astimezone(UTC).isoformat()

    fingerprint: str = f"{sorted_cols}|{limit}|{cursor_str}"
    query_hash: str = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:16]
    cache_key: str = f"non_auth:study_backend:v1:records:{table_name}:{query_hash}"
    return cache_key


def set_orjson_dtype_default(obj: Any) -> str:
    """Set default argument of orjson.dumps!

    Args:
        obj (Any): object to be serialized.

    Returns:
        str(obj): string casted object to be serialized.

    Raises:
        TypeError: if an object can't be serialized.
    """
    if isinstance(obj, Decimal):
        return str(obj)
    error_msg: str = f"Object of type {type(obj)} is not JSON serializable"
    raise TypeError(error_msg)


def get_formatted_cursor(records: list[dict[str, Any]], limit: int, has_more: bool) -> str | None:
    """Get the formatted cursor with which pagination is enforced for a GET request!"""
    if len(records) > limit:
        records = records[:-1]
        has_more = True

    raw_next_cursor = records[-1]["created_at"] if has_more and len(records) > 0 else None

    formatted_cursor: str | None = (
        raw_next_cursor.isoformat() if isinstance(raw_next_cursor, datetime) else raw_next_cursor
    )
    return formatted_cursor


def get_data_for_response(
    records: list[dict[str, Any]], limit: int, formatted_cursor: str | None, has_more: bool
) -> dict[str, Any]:
    """Return data for GET API endpoint response!"""
    data: dict[str, Any] = {
        "data": records,
        "metadata": {
            "limit": limit,
            "next_cursor": formatted_cursor,
            "has_more": has_more,
        },
    }
    return data


async def check_for_redis_cache_hit(
    cache_key: str, redis_client: Redis, logger: logging.Logger
) -> list[dict[str, Any]] | None:
    """Check if the request hit the cache or not!"""
    try:
        cached_data = await redis_client.get(cache_key)
        if cached_data:
            logger.debug("CACHE HIT: retrieved %s from Redis", cache_key)
            return orjson.loads(cached_data)
    except (RedisError, orjson.JSONDecodeError) as e:
        logger.warning("Redis cache read failed, falling back to DB: %s", e)


async def write_to_redis_cache(  # pylint: disable=too-many-positional-arguments
    payload: bytes,
    cache_key: str,
    redis_client: Redis,
    logger: logging.Logger,
    max_size_bytes: int = 1024 * 1024,
    ttl: int = 300,
) -> None:
    """Cap the size of the payload to be cached in Redis!

    Args:
        payload (bytes): The serialized payload to be cached.
        cache_key (str): The key to use for caching the payload in Redis.
        redis_client (Redis): The Redis client instance.
        logger (logging.Logger): The logger instance for logging messages.
        max_size_bytes (int): The maximum size of the payload in bytes. Default is 1MB.
        ttl (int): The time-to-live for the cached payload in seconds. Default is 300.

    """
    if len(payload) <= max_size_bytes:
        try:
            await redis_client.setex(name=cache_key, time=ttl, value=payload)
        except RedisError as e:
            logger.warning("Redis cache write failed, ignoring: %s", e)
    else:
        logger.debug(
            "Skipping cache write for %s: payload %d bytes exceeds %d byte cap",
            cache_key,
            len(payload),
            max_size_bytes,
        )
