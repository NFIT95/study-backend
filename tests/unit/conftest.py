"""Shared offline mocks and fixtures for unit tests."""

from collections.abc import AsyncIterator, Callable, Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, create_autospec

import pytest
from fastapi import Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from study_backend.middleware import request_id_context


@pytest.fixture
def mock_async_engine() -> MagicMock:
    """Creates a spec-enforced mock of SQLAlchemy's ``AsyncEngine``.

    Returns:
        MagicMock: An autospec mock conforming to the ``AsyncEngine``
        interface.
    """
    return create_autospec(AsyncEngine, instance=True)


@pytest.fixture
def mock_async_connection() -> MagicMock:
    """Creates a spec-enforced mock of SQLAlchemy's ``AsyncConnection``.

    Explicitly binds ``AsyncMock`` to ``stream`` because SQLAlchemy declares it
    as a synchronous method returning an awaitable ``AsyncResult``.

    Returns:
        MagicMock: An autospec mock conforming to the ``AsyncConnection``
        interface.
    """
    conn = create_autospec(AsyncConnection, instance=True)
    conn.stream = AsyncMock()
    return conn


@pytest.fixture
def make_mock_redis_client() -> Callable[[], MagicMock]:
    """Provides a factory for creating independent spec-enforced Redis mocks.

    Explicitly binds ``AsyncMock`` to Redis command methods that return
    awaitables via sync wrappers in ``redis-py`` so they can be awaited and
    verified with ``assert_awaited_*``.

    Returns:
        Callable[[], MagicMock]: A zero-argument factory returning a new
        autospec ``Redis`` client mock on each call.
    """

    def _factory() -> MagicMock:
        client = create_autospec(Redis, instance=True)
        client.ping = AsyncMock(return_value=True)
        client.get = AsyncMock(return_value=None)
        client.set = AsyncMock(return_value=True)
        client.setex = AsyncMock(return_value=True)
        client.delete = AsyncMock(return_value=1)
        client.aclose = AsyncMock(return_value=None)
        return client

    return _factory


@pytest.fixture
def mock_redis_client(make_mock_redis_client: Callable[[], MagicMock]) -> MagicMock:
    """Creates a single spec-enforced mock of ``redis.asyncio.Redis``.

    Args:
        make_mock_redis_client: Factory fixture for creating Redis client mocks.

    Returns:
        MagicMock: An autospec mock conforming to the ``Redis`` interface.
    """
    return make_mock_redis_client()


@pytest.fixture
def make_request() -> Callable[..., Request]:
    """Provides a factory for constructing minimal ASGI-backed ``Request`` objects.

    Returns:
        Callable[..., Request]: A factory accepting optional ``method``,
        ``path``, and ``headers`` keyword arguments and returning a
        ``fastapi.Request`` instance.
    """

    def _factory(
        method: str = "GET",
        path: str = "/v1/trades",
        headers: dict[str, str] | None = None,
    ) -> Request:
        raw_headers = [
            (key.lower().encode("latin-1"), value.encode("latin-1"))
            for key, value in (headers or {}).items()
        ]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("utf-8"),
            "query_string": b"",
            "headers": raw_headers,
        }
        return Request(scope)

    return _factory


@pytest.fixture(autouse=True)
def reset_request_id_context() -> Iterator[None]:
    """Ensures ``request_id_context`` starts clean and is reset after each test.

    Yields:
        None: Control to the test with ``request_id_context`` set to ``None``.
    """
    token = request_id_context.set(None)
    try:
        yield
    finally:
        request_id_context.reset(token)


@pytest.fixture
def make_async_row_stream() -> Callable[..., AsyncIterator[dict[str, Any]]]:
    """Provides a factory for async row generators backing SSE streaming mocks.

    Returns:
        Callable[..., AsyncIterator[dict[str, Any]]]: A factory accepting a
        list of row dicts and an optional trailing exception to raise after
        yielding all rows.
    """

    async def _stream(
        rows: list[dict[str, Any]],
        error: BaseException | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        for row in rows:
            yield row
        if error is not None:
            raise error

    return _stream


@pytest.fixture
def collect_stream_chunks() -> Callable[[StreamingResponse], Awaitable[list[bytes]]]:
    """Provides a helper coroutine to drain a ``StreamingResponse`` into ``bytes`` chunks.

    Returns:
        Callable[[StreamingResponse], Awaitable[list[bytes]]]: An async helper
        that consumes ``response.body_iterator`` and returns all emitted chunks.
    """

    async def _collect(response: StreamingResponse) -> list[bytes]:
        chunks: list[bytes] = []
        async for chunk in response.body_iterator:
            if isinstance(chunk, str):
                chunks.append(chunk.encode("utf-8"))
            else:
                chunks.append(bytes(chunk))
        return chunks

    return _collect
