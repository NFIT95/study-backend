"""Module to store unit tests for PostgreSQL and Redis health-check utilities."""

import logging
from collections.abc import Callable
from unittest.mock import MagicMock

import pytest
from redis.exceptions import RedisError
from sqlalchemy.exc import OperationalError, SQLAlchemyError

from study_backend import utils as utils_module
from study_backend.utils import check_postgres, check_redis


async def test_check_postgres_returns_connected(
    mock_async_engine: MagicMock,
    mock_async_connection: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies ``check_postgres`` executes ``SELECT 1`` and returns ``"connected"``.

    Args:
        mock_async_engine: Autospec ``AsyncEngine`` mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock yielded by ``connect``.
        monkeypatch: Pytest fixture used to patch ``db_engine.async_db_engine``.
    """
    mock_async_engine.connect.return_value.__aenter__.return_value = mock_async_connection
    monkeypatch.setattr(utils_module.db_engine, "async_db_engine", mock_async_engine)

    status = await check_postgres()

    assert status == "connected"
    mock_async_engine.connect.assert_called_once()
    mock_async_connection.execute.assert_awaited_once()
    executed_stmt = mock_async_connection.execute.await_args.args[0]
    assert str(executed_stmt) == "SELECT 1"


async def test_check_postgres_returns_disconnected_when_engine_uninitialized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies ``"disconnected"`` is returned when the engine is ``None``.

    Args:
        monkeypatch: Pytest fixture used to set ``db_engine.async_db_engine`` to ``None``.
    """
    monkeypatch.setattr(utils_module.db_engine, "async_db_engine", None)

    status = await check_postgres()

    assert status == "disconnected"


@pytest.mark.parametrize(
    "db_error",
    [
        TimeoutError("query timed out"),
        SQLAlchemyError("database error"),
        OperationalError("SELECT 1", {}, Exception("connection lost")),
        OSError("network unreachable"),
        RuntimeError("event loop closed"),
    ],
)
async def test_check_postgres_returns_disconnected_on_execute_error(
    mock_async_engine: MagicMock,
    mock_async_connection: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    db_error: Exception,
) -> None:
    """Verifies handled query execution errors log a warning and return ``"disconnected"``.

    Args:
        mock_async_engine: Autospec ``AsyncEngine`` mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock configured to fail.
        monkeypatch: Pytest fixture used to patch ``db_engine.async_db_engine``.
        caplog: Pytest fixture used to capture emitted log records.
        db_error: Expected exception raised by ``conn.execute``.
    """
    mock_async_connection.execute.side_effect = db_error
    mock_async_engine.connect.return_value.__aenter__.return_value = mock_async_connection
    monkeypatch.setattr(utils_module.db_engine, "async_db_engine", mock_async_engine)

    with caplog.at_level(logging.WARNING, logger="study_backend.utils"):
        status = await check_postgres()

    assert status == "disconnected"
    assert any("PostgreSQL readiness check failed:" in msg for msg in caplog.messages)


@pytest.mark.parametrize(
    "connect_error",
    [
        TimeoutError("connect timed out"),
        SQLAlchemyError("pool exhausted"),
        OSError("connection refused"),
        RuntimeError("engine disposed"),
    ],
)
async def test_check_postgres_returns_disconnected_on_connect_error(
    mock_async_engine: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    connect_error: Exception,
) -> None:
    """Verifies handled connection acquisition errors log a warning and return ``"disconnected"``.

    Args:
        mock_async_engine: Autospec ``AsyncEngine`` mock configured to fail on connect.
        monkeypatch: Pytest fixture used to patch ``db_engine.async_db_engine``.
        caplog: Pytest fixture used to capture emitted log records.
        connect_error: Expected exception raised when entering ``engine.connect()``.
    """
    mock_async_engine.connect.return_value.__aenter__.side_effect = connect_error
    monkeypatch.setattr(utils_module.db_engine, "async_db_engine", mock_async_engine)

    with caplog.at_level(logging.WARNING, logger="study_backend.utils"):
        status = await check_postgres()

    assert status == "disconnected"
    assert any("PostgreSQL readiness check failed:" in msg for msg in caplog.messages)


async def test_check_postgres_propagates_unexpected_error(
    mock_async_engine: MagicMock,
    mock_async_connection: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies unhandled exceptions are not silently swallowed by ``check_postgres``.

    Args:
        mock_async_engine: Autospec ``AsyncEngine`` mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock configured to fail.
        monkeypatch: Pytest fixture used to patch ``db_engine.async_db_engine``.
    """
    mock_async_connection.execute.side_effect = ValueError("unexpected bug")
    mock_async_engine.connect.return_value.__aenter__.return_value = mock_async_connection
    monkeypatch.setattr(utils_module.db_engine, "async_db_engine", mock_async_engine)

    with pytest.raises(ValueError, match="unexpected bug"):
        await check_postgres()


async def test_check_redis_returns_connected_when_both_clients_respond(
    make_mock_redis_client: Callable[[], MagicMock],
) -> None:
    """Verifies ``check_redis`` pings both clients and returns ``"connected"``.

    Args:
        make_mock_redis_client: Factory fixture for creating autospec Redis mocks.
    """
    auth_client = make_mock_redis_client()
    non_auth_client = make_mock_redis_client()

    status = await check_redis(auth_client, non_auth_client)

    assert status == "connected"
    auth_client.ping.assert_awaited_once()
    non_auth_client.ping.assert_awaited_once()


async def test_check_redis_returns_auth_disconnected_when_auth_client_is_none(
    make_mock_redis_client: Callable[[], MagicMock],
) -> None:
    """Verifies ``None`` auth client short-circuits before pinging non-auth Redis.

    Args:
        make_mock_redis_client: Factory fixture for creating autospec Redis mocks.
    """
    non_auth_client = make_mock_redis_client()

    status = await check_redis(None, non_auth_client)

    assert status == "auth redis cache server disconnected"
    non_auth_client.ping.assert_not_awaited()


@pytest.mark.parametrize(
    "redis_error",
    [
        TimeoutError("ping timed out"),
        RedisError("auth redis down"),
        OSError("connection reset"),
        RuntimeError("event loop closed"),
    ],
)
async def test_check_redis_returns_auth_disconnected_on_auth_ping_error(
    make_mock_redis_client: Callable[[], MagicMock],
    caplog: pytest.LogCaptureFixture,
    redis_error: Exception,
) -> None:
    """Verifies handled auth Redis ping errors log a warning, short-circuit, and report failure.

    Args:
        make_mock_redis_client: Factory fixture for creating autospec Redis mocks.
        caplog: Pytest fixture used to capture emitted log records.
        redis_error: Expected exception raised by ``auth_client.ping``.
    """
    auth_client = make_mock_redis_client()
    non_auth_client = make_mock_redis_client()
    auth_client.ping.side_effect = redis_error

    with caplog.at_level(logging.WARNING, logger="study_backend.utils"):
        status = await check_redis(auth_client, non_auth_client)

    assert status == "auth redis cache server disconnected"
    auth_client.ping.assert_awaited_once()
    non_auth_client.ping.assert_not_awaited()
    assert any("Auth Redis readiness check failed:" in msg for msg in caplog.messages)


async def test_check_redis_returns_non_auth_disconnected_when_non_auth_client_is_none(
    make_mock_redis_client: Callable[[], MagicMock],
) -> None:
    """Verifies ``None`` non-auth client reports non-auth disconnection after auth ping.

    Args:
        make_mock_redis_client: Factory fixture for creating autospec Redis mocks.
    """
    auth_client = make_mock_redis_client()

    status = await check_redis(auth_client, None)

    assert status == "non-auth redis cache server disconnected"
    auth_client.ping.assert_awaited_once()


@pytest.mark.parametrize(
    "redis_error",
    [
        TimeoutError("ping timed out"),
        RedisError("non-auth redis down"),
        OSError("connection reset"),
        RuntimeError("event loop closed"),
    ],
)
async def test_check_redis_returns_non_auth_disconnected_on_non_auth_ping_error(
    make_mock_redis_client: Callable[[], MagicMock],
    caplog: pytest.LogCaptureFixture,
    redis_error: Exception,
) -> None:
    """Verifies handled non-auth Redis ping errors log a warning and report disconnection.

    Args:
        make_mock_redis_client: Factory fixture for creating autospec Redis mocks.
        caplog: Pytest fixture used to capture emitted log records.
        redis_error: Expected exception raised by ``non_auth_client.ping``.
    """
    auth_client = make_mock_redis_client()
    non_auth_client = make_mock_redis_client()
    non_auth_client.ping.side_effect = redis_error

    with caplog.at_level(logging.WARNING, logger="study_backend.utils"):
        status = await check_redis(auth_client, non_auth_client)

    assert status == "non-auth redis cache server disconnected"
    auth_client.ping.assert_awaited_once()
    non_auth_client.ping.assert_awaited_once()
    assert any("Non-auth Redis readiness check failed:" in msg for msg in caplog.messages)


async def test_check_redis_propagates_unexpected_error(
    make_mock_redis_client: Callable[[], MagicMock],
) -> None:
    """Verifies unhandled exceptions from Redis ping are not swallowed.

    Args:
        make_mock_redis_client: Factory fixture for creating autospec Redis mocks.
    """
    auth_client = make_mock_redis_client()
    non_auth_client = make_mock_redis_client()
    auth_client.ping.side_effect = ValueError("unexpected error")

    with pytest.raises(ValueError, match="unexpected error"):
        await check_redis(auth_client, non_auth_client)
