"""Module to store unit tests for FastAPI application lifespan and core dependency providers."""

import logging
from collections.abc import Callable
from unittest.mock import MagicMock, call, create_autospec

import pytest
from fastapi import FastAPI, Request
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from study_backend import dependencies as dependencies_module
from study_backend.database.engine import DbEngine
from study_backend.dependencies import (
    get_auth_redis_cache_client,
    get_db_connection,
    get_non_auth_redis_cache_client,
    lifespan,
)


@pytest.fixture
def dummy_app() -> FastAPI:
    """Creates a minimal FastAPI application instance for isolated testing.

    Returns:
        FastAPI: A bare FastAPI instance with no routes or middleware attached.
    """
    return FastAPI()


@pytest.fixture
def mock_request(dummy_app: FastAPI) -> MagicMock:
    """Creates a spec-enforced ``Request`` mock bound to ``dummy_app``.

    Args:
        dummy_app: Minimal FastAPI application attached to the mock request.

    Returns:
        MagicMock: An autospec ``Request`` mock whose ``app`` attribute points
        to ``dummy_app``.
    """
    request = create_autospec(Request, instance=True)
    request.app = dummy_app
    return request


@pytest.fixture
def patched_lifespan_resources(
    monkeypatch: pytest.MonkeyPatch,
    make_mock_redis_client: Callable[[], MagicMock],
) -> dict[str, MagicMock]:
    """Patches database engine, Redis factory, and settings for lifespan tests.

    Args:
        monkeypatch: Pytest fixture used to patch module globals and settings.
        make_mock_redis_client: Factory fixture for creating Redis client mocks.

    Returns:
        dict[str, MagicMock]: Dictionary containing ``db_engine``,
        ``auth_redis``, ``non_auth_redis``, ``from_url``, and
        ``redis_tls_kwargs`` mocks.
    """
    mock_db_engine = create_autospec(DbEngine, instance=True)
    auth_redis = make_mock_redis_client()
    non_auth_redis = make_mock_redis_client()
    mock_from_url = MagicMock(side_effect=[auth_redis, non_auth_redis])
    mock_tls_kwargs = MagicMock(return_value={"ssl_cert_reqs": "required"})

    monkeypatch.setattr(dependencies_module, "db_engine", mock_db_engine)
    monkeypatch.setattr(dependencies_module.Redis, "from_url", mock_from_url)
    monkeypatch.setattr(
        dependencies_module.settings,
        "auth_redis_cache_url",
        "rediss://auth-host:6379/0",
    )
    monkeypatch.setattr(
        dependencies_module.settings,
        "non_auth_redis_cache_url",
        "rediss://cache-host:6379/1",
    )
    monkeypatch.setattr(
        type(dependencies_module.settings),
        "redis_tls_kwargs",
        mock_tls_kwargs,
    )
    return {
        "db_engine": mock_db_engine,
        "auth_redis": auth_redis,
        "non_auth_redis": non_auth_redis,
        "from_url": mock_from_url,
        "redis_tls_kwargs": mock_tls_kwargs,
    }


async def test_lifespan_startup_and_graceful_shutdown(
    dummy_app: FastAPI,
    patched_lifespan_resources: dict[str, MagicMock],
) -> None:
    """Verifies lifespan initializes all resources on startup and closes them on exit.

    Args:
        dummy_app: Minimal FastAPI application under test.
        patched_lifespan_resources: Patched engine, Redis, and settings mocks.
    """
    async with lifespan(dummy_app):
        assert dummy_app.state.is_started is True
        assert dummy_app.state.auth_redis_cache_client is patched_lifespan_resources["auth_redis"]
        assert (
            dummy_app.state.non_auth_redis_cache_client
            is patched_lifespan_resources["non_auth_redis"]
        )

    assert dummy_app.state.is_started is False
    patched_lifespan_resources["db_engine"].initialize_db_async_engine.assert_called_once()
    assert patched_lifespan_resources["from_url"].call_args_list == [
        call(
            "rediss://auth-host:6379/0",
            decode_responses=False,
            socket_connect_timeout=5,
            socket_timeout=5,
            ssl_cert_reqs="required",
        ),
        call(
            "rediss://cache-host:6379/1",
            decode_responses=False,
            socket_connect_timeout=5,
            socket_timeout=5,
            ssl_cert_reqs="required",
        ),
    ]
    patched_lifespan_resources["db_engine"].shut_db_async_engine_down.assert_awaited_once()
    patched_lifespan_resources["auth_redis"].aclose.assert_awaited_once()
    patched_lifespan_resources["non_auth_redis"].aclose.assert_awaited_once()


async def test_lifespan_startup_failure_leaves_app_unstarted(
    dummy_app: FastAPI,
    patched_lifespan_resources: dict[str, MagicMock],
) -> None:
    """Verifies startup errors propagate and keep ``is_started`` set to ``False``.

    Args:
        dummy_app: Minimal FastAPI application under test.
        patched_lifespan_resources: Patched engine, Redis, and settings mocks.
    """
    patched_lifespan_resources["db_engine"].initialize_db_async_engine.side_effect = ValueError(
        "DATABASE_URL environment variable is missing!"
    )

    with pytest.raises(ValueError, match="DATABASE_URL environment variable is missing!"):
        async with lifespan(dummy_app):
            pass

    assert dummy_app.state.is_started is False
    patched_lifespan_resources["from_url"].assert_not_called()


async def test_lifespan_cleans_up_resources_when_body_raises(
    dummy_app: FastAPI,
    patched_lifespan_resources: dict[str, MagicMock],
) -> None:
    """Verifies teardown still runs if an exception occurs while the app is running.

    Args:
        dummy_app: Minimal FastAPI application under test.
        patched_lifespan_resources: Patched engine, Redis, and settings mocks.
    """
    with pytest.raises(RuntimeError, match="Unexpected runtime crash"):
        async with lifespan(dummy_app):
            error_msg: str = "Unexpected runtime crash"
            raise RuntimeError(error_msg)

    assert dummy_app.state.is_started is False
    patched_lifespan_resources["db_engine"].shut_db_async_engine_down.assert_awaited_once()
    patched_lifespan_resources["auth_redis"].aclose.assert_awaited_once()
    patched_lifespan_resources["non_auth_redis"].aclose.assert_awaited_once()


@pytest.mark.parametrize(
    "shutdown_error",
    [
        SQLAlchemyError("db error"),
        OSError("socket closed"),
        TimeoutError("timed out"),
        RuntimeError("loop closed"),
    ],
)
async def test_lifespan_logs_db_shutdown_error_and_closes_redis_clients(
    dummy_app: FastAPI,
    patched_lifespan_resources: dict[str, MagicMock],
    shutdown_error: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies DB shutdown errors are logged without skipping Redis cleanup.

    Args:
        dummy_app: Minimal FastAPI application under test.
        patched_lifespan_resources: Patched engine, Redis, and settings mocks.
        shutdown_error: Exception raised by ``shut_db_async_engine_down``.
        caplog: Pytest fixture used to capture emitted log records.
    """
    patched_lifespan_resources["db_engine"].shut_db_async_engine_down.side_effect = shutdown_error

    with caplog.at_level(logging.ERROR, logger="study_backend.dependencies"):
        async with lifespan(dummy_app):
            pass

    assert dummy_app.state.is_started is False
    assert "Error shutting down Postgresql engine!" in caplog.messages
    patched_lifespan_resources["auth_redis"].aclose.assert_awaited_once()
    patched_lifespan_resources["non_auth_redis"].aclose.assert_awaited_once()


@pytest.mark.parametrize(
    "shutdown_error",
    [
        RedisError("redis failure"),
        OSError("connection reset"),
        TimeoutError("timed out"),
        RuntimeError("loop closed"),
    ],
)
async def test_lifespan_logs_auth_redis_close_error_and_closes_non_auth_client(
    dummy_app: FastAPI,
    patched_lifespan_resources: dict[str, MagicMock],
    shutdown_error: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies auth Redis close errors are logged without skipping non-auth cleanup.

    Args:
        dummy_app: Minimal FastAPI application under test.
        patched_lifespan_resources: Patched engine, Redis, and settings mocks.
        shutdown_error: Exception raised by ``auth_redis.aclose``.
        caplog: Pytest fixture used to capture emitted log records.
    """
    patched_lifespan_resources["auth_redis"].aclose.side_effect = shutdown_error

    with caplog.at_level(logging.ERROR, logger="study_backend.dependencies"):
        async with lifespan(dummy_app):
            pass

    assert "Error closing Redis auth client!" in caplog.messages
    patched_lifespan_resources["non_auth_redis"].aclose.assert_awaited_once()


@pytest.mark.parametrize(
    "shutdown_error",
    [
        RedisError("redis failure"),
        OSError("connection reset"),
        TimeoutError("timed out"),
        RuntimeError("loop closed"),
    ],
)
async def test_lifespan_logs_non_auth_redis_close_error(
    dummy_app: FastAPI,
    patched_lifespan_resources: dict[str, MagicMock],
    shutdown_error: Exception,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies non-auth Redis close errors are caught and logged cleanly.

    Args:
        dummy_app: Minimal FastAPI application under test.
        patched_lifespan_resources: Patched engine, Redis, and settings mocks.
        shutdown_error: Exception raised by ``non_auth_redis.aclose``.
        caplog: Pytest fixture used to capture emitted log records.
    """
    patched_lifespan_resources["non_auth_redis"].aclose.side_effect = shutdown_error

    with caplog.at_level(logging.ERROR, logger="study_backend.dependencies"):
        async with lifespan(dummy_app):
            pass

    assert "Error closing Redis non-auth client!" in caplog.messages


def test_get_non_auth_redis_cache_client_returns_state_client(
    dummy_app: FastAPI,
    mock_request: MagicMock,
    mock_redis_client: MagicMock,
) -> None:
    """Verifies the non-auth Redis dependency returns the client from ``app.state``.

    Args:
        dummy_app: Minimal FastAPI application holding the state attribute.
        mock_request: Autospec ``Request`` mock referencing ``dummy_app``.
        mock_redis_client: Autospec ``Redis`` client mock.
    """
    dummy_app.state.non_auth_redis_cache_client = mock_redis_client

    result = get_non_auth_redis_cache_client(mock_request)

    assert result is mock_redis_client


def test_get_non_auth_redis_cache_client_raises_when_missing(
    mock_request: MagicMock,
) -> None:
    """Verifies ``AttributeError`` is raised if the non-auth Redis client is unset.

    Args:
        mock_request: Autospec ``Request`` mock whose ``app.state`` is empty.
    """
    with pytest.raises(AttributeError, match="non_auth_redis_cache_client"):
        get_non_auth_redis_cache_client(mock_request)


def test_get_auth_redis_cache_client_returns_state_client(
    dummy_app: FastAPI,
    mock_request: MagicMock,
    mock_redis_client: MagicMock,
) -> None:
    """Verifies the auth Redis dependency returns the client from ``app.state``.

    Args:
        dummy_app: Minimal FastAPI application holding the state attribute.
        mock_request: Autospec ``Request`` mock referencing ``dummy_app``.
        mock_redis_client: Autospec ``Redis`` client mock.
    """
    dummy_app.state.auth_redis_cache_client = mock_redis_client

    result = get_auth_redis_cache_client(mock_request)

    assert result is mock_redis_client


def test_get_auth_redis_cache_client_raises_when_missing(
    mock_request: MagicMock,
) -> None:
    """Verifies ``AttributeError`` is raised if the auth Redis client is unset.

    Args:
        mock_request: Autospec ``Request`` mock whose ``app.state`` is empty.
    """
    with pytest.raises(AttributeError, match="auth_redis_cache_client"):
        get_auth_redis_cache_client(mock_request)


async def test_get_db_connection_yields_connection_and_closes_context(
    mock_async_engine: MagicMock,
    mock_async_connection: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies ``get_db_connection`` yields an active connection and exits cleanly.

    Args:
        mock_async_engine: Autospec ``AsyncEngine`` mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock yielded by ``connect``.
        monkeypatch: Pytest fixture used to patch ``db_engine.async_db_engine``.
    """
    mock_async_engine.connect.return_value.__aenter__.return_value = mock_async_connection
    monkeypatch.setattr(dependencies_module.db_engine, "async_db_engine", mock_async_engine)

    conn_gen = get_db_connection()
    yielded_conn = await anext(conn_gen)

    assert yielded_conn is mock_async_connection
    mock_async_engine.connect.assert_called_once()
    mock_async_engine.connect.return_value.__aenter__.assert_awaited_once()

    with pytest.raises(StopAsyncIteration):
        await anext(conn_gen)

    mock_async_engine.connect.return_value.__aexit__.assert_awaited_once()


async def test_get_db_connection_raises_when_engine_uninitialized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies ``RuntimeError`` is raised when ``db_engine`` is not initialized.

    Args:
        monkeypatch: Pytest fixture used to set ``db_engine.async_db_engine`` to ``None``.
    """
    monkeypatch.setattr(dependencies_module.db_engine, "async_db_engine", None)

    conn_gen = get_db_connection()
    with pytest.raises(RuntimeError, match="Database engine is not initialized"):
        await anext(conn_gen)
