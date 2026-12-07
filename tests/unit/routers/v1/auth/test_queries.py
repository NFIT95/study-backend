"""Module to store unit tests for AuthQueryService read-through cached user lookups."""

import logging
from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from redis.exceptions import RedisError
from sqlalchemy import Boolean, Column, DateTime, MetaData, String, Table
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from study_backend.routers.v1.auth.queries import AuthQueryService, UserInDB
from study_backend.routers.v1.auth.utils import generate_cache_key


@pytest.fixture
def auth_metadata() -> MetaData:
    """Creates an isolated SQLAlchemy ``MetaData`` containing ``oltp.users``.

    Returns:
        MetaData: A ``MetaData`` registry with the ``oltp.users`` table
        definition required by ``AuthQueryService``.
    """
    md = MetaData()
    Table(
        "users",
        md,
        Column("user_uuid", PG_UUID(as_uuid=True), primary_key=True),
        Column("username", String, nullable=False),
        Column("hashed_password", String, nullable=False),
        Column("is_active", Boolean, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        schema="oltp",
    )
    return md


@pytest.fixture
def auth_query_service(
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    auth_metadata: MetaData,
) -> AuthQueryService:
    """Provides an ``AuthQueryService`` wired with offline mocks.

    Args:
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        auth_metadata: Isolated ``MetaData`` containing ``oltp.users``.

    Returns:
        AuthQueryService: Configured service instance under test.
    """
    return AuthQueryService(
        connection=mock_async_connection,
        redis_client=mock_redis_client,
        metadata=auth_metadata,
    )


def _user_to_db_row(user: UserInDB) -> dict[str, Any]:
    """Converts a ``UserInDB`` model into the labeled row mapping returned by SQLAlchemy.

    Args:
        user: ``UserInDB`` instance to serialize as a database row mapping.

    Returns:
        dict[str, Any]: Mapping with ``users_<column>`` keys matching
        ``AuthQueryService``'s ``SELECT`` labels.
    """
    return {
        "users_user_uuid": user.user_uuid,
        "users_username": user.username,
        "users_hashed_password": user.hashed_password,
        "users_is_active": user.is_active,
        "users_created_at": user.created_at,
    }


def test_init_accepts_custom_auth_columns(
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    auth_metadata: MetaData,
) -> None:
    """Verifies ``AuthQueryService`` stores custom ``auth_columns`` when provided.

    Args:
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        auth_metadata: Isolated ``MetaData`` containing ``oltp.users``.
    """
    custom_cols = ("user_uuid", "username")

    service = AuthQueryService(
        connection=mock_async_connection,
        redis_client=mock_redis_client,
        metadata=auth_metadata,
        auth_columns=custom_cols,
    )

    assert service.auth_columns == custom_cols


async def test_get_user_by_username_cache_hit_skips_db(
    auth_query_service: AuthQueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_user_in_db: Callable[..., UserInDB],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a Redis cache hit returns the user without querying PostgreSQL.

    Args:
        auth_query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
        caplog: Pytest fixture used to capture emitted log records.
    """
    expected_user = make_user_in_db(username="alice")
    expected_key = generate_cache_key("username", "alice")
    mock_redis_client.get.return_value = expected_user.model_dump_json().encode("utf-8")

    with caplog.at_level(logging.DEBUG, logger="study_backend.routers.v1.auth.queries"):
        result = await auth_query_service.get_user_by_username("alice")

    assert result == expected_user
    mock_redis_client.get.assert_awaited_once_with(expected_key)
    mock_async_connection.execute.assert_not_awaited()
    mock_redis_client.setex.assert_not_awaited()
    assert "CACHE HIT: retrieved auth user by username" in caplog.messages


async def test_get_user_by_uuid_cache_hit_skips_db(
    auth_query_service: AuthQueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    sample_user_uuid: UUID,
    make_user_in_db: Callable[..., UserInDB],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies UUID lookup returns the cached user without querying PostgreSQL.

    Args:
        auth_query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        sample_user_uuid: Deterministic UUID used for lookup.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
        caplog: Pytest fixture used to capture emitted log records.
    """
    expected_user = make_user_in_db(user_uuid=sample_user_uuid)
    expected_key = generate_cache_key("user_uuid", sample_user_uuid)
    mock_redis_client.get.return_value = expected_user.model_dump_json().encode("utf-8")

    with caplog.at_level(logging.DEBUG, logger="study_backend.routers.v1.auth.queries"):
        result = await auth_query_service.get_user_by_uuid(sample_user_uuid)

    assert result == expected_user
    mock_redis_client.get.assert_awaited_once_with(expected_key)
    mock_async_connection.execute.assert_not_awaited()
    mock_redis_client.setex.assert_not_awaited()
    assert "CACHE HIT: retrieved auth user by user_uuid" in caplog.messages


async def test_get_user_by_username_cache_miss_queries_db_and_populates_cache(
    auth_query_service: AuthQueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    make_user_in_db: Callable[..., UserInDB],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a cache miss fetches from PostgreSQL and writes back with a 300s TTL.

    Args:
        auth_query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
        caplog: Pytest fixture used to capture emitted log records.
    """
    expected_user = make_user_in_db(username="bob")
    expected_key = generate_cache_key("username", "bob")
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(
        first_row=_user_to_db_row(expected_user)
    )

    with caplog.at_level(logging.DEBUG, logger="study_backend.routers.v1.auth.queries"):
        result = await auth_query_service.get_user_by_username("bob")

    assert result == expected_user
    mock_redis_client.get.assert_awaited_once_with(expected_key)
    mock_async_connection.execute.assert_awaited_once()
    executed_query = str(mock_async_connection.execute.await_args.args[0])
    assert "oltp.users.username = :username_1" in executed_query
    mock_redis_client.setex.assert_awaited_once_with(
        name=expected_key,
        time=300,
        value=expected_user.model_dump_json(),
    )
    assert "CACHE MISS: no auth user found in cache by username" in caplog.messages
    assert "CACHE MISS: retrieved user auth data from PostgreSQL!" in caplog.messages


async def test_get_user_by_uuid_cache_miss_queries_db_and_populates_cache(
    auth_query_service: AuthQueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    sample_user_uuid: UUID,
    make_user_in_db: Callable[..., UserInDB],
) -> None:
    """Verifies UUID cache miss queries ``oltp.users.user_uuid`` and caches the result.

    Args:
        auth_query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        sample_user_uuid: Deterministic UUID used for lookup.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
    """
    expected_user = make_user_in_db(user_uuid=sample_user_uuid)
    expected_key = generate_cache_key("user_uuid", sample_user_uuid)
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(
        first_row=_user_to_db_row(expected_user)
    )

    result = await auth_query_service.get_user_by_uuid(sample_user_uuid)

    assert result == expected_user
    executed_query = str(mock_async_connection.execute.await_args.args[0])
    assert "oltp.users.user_uuid = :user_uuid_1" in executed_query
    mock_redis_client.setex.assert_awaited_once_with(
        name=expected_key,
        time=300,
        value=expected_user.model_dump_json(),
    )


async def test_fetch_user_returns_none_when_absent_in_cache_and_db(
    auth_query_service: AuthQueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
) -> None:
    """Verifies ``None`` is returned and nothing is cached when user does not exist.

    Args:
        auth_query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
    """
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(first_row=None)

    result = await auth_query_service.get_user_by_username("ghost_user")

    assert result is None
    mock_async_connection.execute.assert_awaited_once()
    mock_redis_client.setex.assert_not_awaited()


@pytest.mark.parametrize(
    "read_error",
    [
        RedisError("redis connection refused"),
        ValueError("corrupt payload"),
    ],
)
async def test_fetch_user_falls_back_to_db_on_redis_read_exception(
    auth_query_service: AuthQueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    make_user_in_db: Callable[..., UserInDB],
    caplog: pytest.LogCaptureFixture,
    read_error: Exception,
) -> None:
    """Verifies handled cache read exceptions log a warning and fall back to PostgreSQL.

    Args:
        auth_query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
        caplog: Pytest fixture used to capture emitted log records.
        read_error: Exception raised by ``redis_client.get``.
    """
    expected_user = make_user_in_db(username="fallback_user")
    mock_redis_client.get.side_effect = read_error
    mock_async_connection.execute.return_value = make_mock_db_result(
        first_row=_user_to_db_row(expected_user)
    )

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.queries"):
        result = await auth_query_service.get_user_by_username("fallback_user")

    assert result == expected_user
    mock_async_connection.execute.assert_awaited_once()
    mock_redis_client.setex.assert_awaited_once()
    assert any("Redis cache read failed, falling back to DB:" in msg for msg in caplog.messages)


@pytest.mark.parametrize(
    "corrupt_payload",
    [
        b"not-valid-json",
        b'{"username": "missing_required_fields"}',
    ],
)
async def test_fetch_user_falls_back_to_db_on_invalid_cached_json(
    auth_query_service: AuthQueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    make_user_in_db: Callable[..., UserInDB],
    caplog: pytest.LogCaptureFixture,
    corrupt_payload: bytes,
) -> None:
    """Verifies invalid cached JSON triggers ``ValidationError`` fallback to PostgreSQL.

    Args:
        auth_query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
        caplog: Pytest fixture used to capture emitted log records.
        corrupt_payload: Malformed or schema-invalid JSON bytes returned by Redis.
    """
    expected_user = make_user_in_db(username="recover_user")
    mock_redis_client.get.return_value = corrupt_payload
    mock_async_connection.execute.return_value = make_mock_db_result(
        first_row=_user_to_db_row(expected_user)
    )

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.queries"):
        result = await auth_query_service.get_user_by_username("recover_user")

    assert result == expected_user
    mock_async_connection.execute.assert_awaited_once()
    mock_redis_client.setex.assert_awaited_once()
    assert any("Redis cache read failed, falling back to DB:" in msg for msg in caplog.messages)


async def test_fetch_user_ignores_redis_write_error_and_returns_user(
    auth_query_service: AuthQueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    make_user_in_db: Callable[..., UserInDB],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a ``RedisError`` during ``setex`` is logged and does not fail the lookup.

    Args:
        auth_query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
        caplog: Pytest fixture used to capture emitted log records.
    """
    expected_user = make_user_in_db(username="write_fail_user")
    mock_redis_client.get.return_value = None
    mock_redis_client.setex.side_effect = RedisError("read-only replica")
    mock_async_connection.execute.return_value = make_mock_db_result(
        first_row=_user_to_db_row(expected_user)
    )

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.queries"):
        result = await auth_query_service.get_user_by_username("write_fail_user")

    assert result == expected_user
    mock_redis_client.setex.assert_awaited_once()
    assert any("Redis cache write failed, ignoring:" in msg for msg in caplog.messages)
