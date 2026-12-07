"""Module to store utils focused on API queries to the Postgresql db!"""

import hashlib
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import orjson
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import Result

from study_backend.routers.v1.configs import ENRICHED_CACHE_DEPENDENCIES

logger = logging.getLogger(__name__)


def get_select_cols_and_filters(
    table_specs: Sequence[tuple[str, Sequence[str]]],
    in_filters: Sequence[tuple[str, str, Sequence[Any] | None]] = (),
) -> list[str]:
    """Builds normalized column and filter tokens for cache key generation.

    Flattens selected table columns and non-empty ``IN`` filter values into
    deterministic ``key:value`` string tokens for Redis cache keys.

    Args:
        table_specs: Sequence of ``(table_name, columns)`` pairs specifying
            the columns selected for each table.
        in_filters: Optional sequence of ``(prefix, column_name, values)``
            tuples representing ``IN`` filter predicates. Entries with ``None``
            or empty ``values`` are skipped.

    Returns:
        list[str]: A list of formatted ``"name:col"`` and ``"prefix:value"`` tokens.
    """
    cache_key_parts: list[str] = [
        *(f"{name}:{col}" for name, cols in table_specs for col in cols),
        *(f"{prefix}:{value}" for prefix, _, values in in_filters if values for value in values),
    ]
    return cache_key_parts


def generate_cache_key(
    select_cols_and_filters: list[str], limit: int, cursor: datetime | None, table_name: str
) -> str:
    """Generate a unique cache key for the query based on selected columns, limit, cursor, and table name.

    Args:
        select_cols_and_filters (list[str]): The list of columns to select from the table and the filters to filter it for.
        limit (int): The maximum number of records to retrieve.
        cursor (datetime | None): The cursor for pagination, if any.
        table_name (str): The name of the database table.

    Returns:
        str: A unique cache key for the query.
    """
    sorted_cols: str = ",".join(sorted(select_cols_and_filters))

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
    """Set default argument of orjson.dumps.

    Args:
        obj(Any): object to be serialized.

    Returns:
        str(obj): string casted object to be serialized.

    Raises:
        TypeError: if an object can't be serialized.
    """
    if isinstance(obj, Decimal):
        return str(obj)
    error_msg: str = f"Object of type {type(obj)} is not JSON serializable"
    raise TypeError(error_msg)


def get_paginated_response_data(
    records: list[dict[str, Any]],
    limit: int,
    cursor_column_name: str = "created_at",
) -> dict[str, Any]:
    """Builds a cursor-paginated response payload from fetched records.

    Expects ``records`` to be queried with ``limit + 1`` items to determine
    whether another page exists. Truncates the returned slice to ``limit`` and
    formats the cursor value from the last included record when additional
    rows are present.

    Args:
        records: List of record dictionaries returned from the database query.
        limit: Maximum number of records to include in the current page.
        cursor_column_name: Key in each record dictionary used to extract the
            next pagination cursor. Defaults to ``"created_at"``.

    Returns:
        dict[str, Any]: A dictionary containing ``"data"`` (sliced to ``limit`` records)
        and ``"metadata"`` with ``"limit"`` and ``"next_cursor"`` (ISO 8601 string
        for ``datetime`` values, raw value otherwise, or ``None`` if on the
        last page).
    """
    formatted_cursor: str | None = None
    if len(records) > limit:
        raw_next_cursor = records[limit - 1][cursor_column_name]
        formatted_cursor = (
            raw_next_cursor.isoformat()
            if isinstance(raw_next_cursor, datetime)
            else raw_next_cursor
        )
    data: dict[str, Any] = {
        "data": records[:limit],
        "metadata": {
            "limit": limit,
            "next_cursor": formatted_cursor,
        },
    }
    return data


async def check_for_redis_cache_hit(
    cache_key: str, redis_client: Redis
) -> list[dict[str, Any]] | None:
    """Attempts to retrieve and deserialize cached records from Redis.

    Queries Redis for ``cache_key`` and decodes the JSON payload using
    ``orjson`` on a cache hit. Logs a warning and returns ``None`` if Redis is
    unavailable or the cached payload is malformed.

    Args:
        cache_key: The Redis key to look up.
        redis_client: Active asynchronous Redis client instance.

    Returns:
        list[dict[str, Any]] | None: The deserialized list of record dictionaries if found in Redis, or
        ``None`` on a cache miss or read/deserialization failure.
    """
    try:
        cached_data = await redis_client.get(cache_key)
        if cached_data:
            logger.debug("CACHE HIT: retrieved %s from Redis", cache_key)
            return orjson.loads(cached_data)
    except (RedisError, orjson.JSONDecodeError) as e:
        logger.warning("Redis cache read failed, falling back to DB: %s", e)


def get_records_from_result(result: Result[Any]) -> list[dict[str, Any]]:
    """Converts a SQLAlchemy execution result into a list of plain dictionaries.

    Extracts all row mappings from ``result`` and normalizes column keys to
    strings.

    Args:
        result: SQLAlchemy ``Result`` object returned from executing a query.

    Returns:
        list[dict[str, Any]]: A list of dictionaries mapping string column names to their
        corresponding row values.
    """
    records: list[dict[str, Any]] = [
        {str(key): value for key, value in row.items()} for row in result.mappings().all()
    ]
    return records


async def write_to_redis_cache(
    payload: bytes,
    cache_key: str,
    redis_client: Redis,
    max_size_bytes: int = 1024 * 1024,
    ttl: int = 300,
) -> None:
    """Cap the size of the payload to be cached in Redis.

    Args:
        payload (bytes): The serialized payload to be cached.
        cache_key (str): The key to use for caching the payload in Redis.
        redis_client (Redis): The Redis client instance.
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


async def invalidate_table_cache(table_name: str, redis_client: Redis) -> None:
    """Invalidate cached read entries for a mutated table and dependent enriched views.

    Scans the non-auth Redis database for keys matching ``table_name`` as well as
    any enriched join caches that depend on ``table_name``, and unlinks them.
    Redis errors are logged and ignored so committed database writes are never
    disrupted by cache unavailability.

    Args:
        table_name: Fully qualified name of the mutated table (e.g., ``"oltp.products"``).
        redis_client: Active asynchronous Redis client connected to the non-auth cache DB.
    """
    cache_targets: tuple[str, ...] = (
        table_name,
        *ENRICHED_CACHE_DEPENDENCIES.get(table_name, ()),
    )
    try:
        for target in cache_targets:
            pattern = f"non_auth:study_backend:v1:records:{target}:*"
            cursor: int = 0
            while True:
                cursor, keys = await redis_client.scan(cursor=cursor, match=pattern, count=100)
                if keys:
                    await redis_client.unlink(*keys)
                if cursor == 0:
                    break
    except RedisError as e:
        logger.warning("Redis cache invalidation failed for %s, ignoring: %s", table_name, e)
