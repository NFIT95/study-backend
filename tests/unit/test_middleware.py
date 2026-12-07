"""Module to store unit tests for CorrelationIdMiddleware."""

import uuid
from collections.abc import Callable
from unittest.mock import AsyncMock

import pytest
from fastapi import Request, Response

from study_backend import middleware as middleware_module
from study_backend.middleware import CorrelationIdMiddleware, request_id_context


@pytest.fixture
def correlation_middleware() -> CorrelationIdMiddleware:
    """Provides a ``CorrelationIdMiddleware`` instance with a mock ASGI app.

    Returns:
        CorrelationIdMiddleware: Middleware instance ready for ``dispatch``
        testing.
    """
    return CorrelationIdMiddleware(app=AsyncMock())


async def test_dispatch_generates_uuid_when_header_missing(
    correlation_middleware: CorrelationIdMiddleware,
    make_request: Callable[..., Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies a UUID is generated, bound to context, echoed, and reset.

    Args:
        correlation_middleware: Middleware instance under test.
        make_request: Factory fixture for building ASGI ``Request`` instances.
        monkeypatch: Pytest fixture used to freeze ``uuid.uuid4``.
    """
    fixed_uuid = uuid.UUID("12345678-1234-5678-1234-567812345678")
    monkeypatch.setattr(middleware_module.uuid, "uuid4", lambda: fixed_uuid)
    request = make_request(method="GET", path="/v1/trades")
    captured_context_id: str | None = None

    async def call_next(_req: Request) -> Response:
        nonlocal captured_context_id
        captured_context_id = request_id_context.get(None)
        return Response(content="ok", status_code=200)

    response = await correlation_middleware.dispatch(request, call_next)

    assert captured_context_id == str(fixed_uuid)
    assert response.headers["X-Correlation-ID"] == str(fixed_uuid)
    assert request_id_context.get(None) is None


@pytest.mark.parametrize("header_name", ["X-Correlation-ID", "x-correlation-id"])
async def test_dispatch_propagates_upstream_correlation_id(
    correlation_middleware: CorrelationIdMiddleware,
    make_request: Callable[..., Request],
    header_name: str,
) -> None:
    """Verifies an incoming correlation header is preserved regardless of casing.

    Args:
        correlation_middleware: Middleware instance under test.
        make_request: Factory fixture for building ASGI ``Request`` instances.
        header_name: Header casing variant supplied on the incoming request.
    """
    upstream_id = "upstream-trace-98765"
    request = make_request(headers={header_name: upstream_id})
    captured_context_id: str | None = None

    async def call_next(_req: Request) -> Response:
        nonlocal captured_context_id
        captured_context_id = request_id_context.get(None)
        return Response(content="ok", status_code=200)

    response = await correlation_middleware.dispatch(request, call_next)

    assert captured_context_id == upstream_id
    assert response.headers["X-Correlation-ID"] == upstream_id
    assert request_id_context.get(None) is None


async def test_dispatch_restores_previous_context_value_on_exit(
    correlation_middleware: CorrelationIdMiddleware,
    make_request: Callable[..., Request],
) -> None:
    """Verifies ``finally`` resets ``request_id_context`` to its prior value.

    Args:
        correlation_middleware: Middleware instance under test.
        make_request: Factory fixture for building ASGI ``Request`` instances.
    """
    outer_token = request_id_context.set("outer-context-id")
    request = make_request(headers={"X-Correlation-ID": "inner-request-id"})
    captured_context_id: str | None = None

    async def call_next(_req: Request) -> Response:
        nonlocal captured_context_id
        captured_context_id = request_id_context.get(None)
        return Response(status_code=204)

    try:
        response = await correlation_middleware.dispatch(request, call_next)
        assert captured_context_id == "inner-request-id"
        assert response.headers["X-Correlation-ID"] == "inner-request-id"
        assert request_id_context.get(None) == "outer-context-id"
    finally:
        request_id_context.reset(outer_token)


async def test_dispatch_resets_context_when_downstream_raises(
    correlation_middleware: CorrelationIdMiddleware,
    make_request: Callable[..., Request],
) -> None:
    """Verifies exceptions propagate while still resetting ``request_id_context``.

    Args:
        correlation_middleware: Middleware instance under test.
        make_request: Factory fixture for building ASGI ``Request`` instances.
    """
    request = make_request(headers={"X-Correlation-ID": "failing-req-id"})
    captured_context_id: str | None = None

    async def failing_call_next(_req: Request) -> Response:
        nonlocal captured_context_id
        captured_context_id = request_id_context.get(None)
        error_msg: str = "Downstream handler crashed"
        raise RuntimeError(error_msg)

    with pytest.raises(RuntimeError, match="Downstream handler crashed"):
        await correlation_middleware.dispatch(request, failing_call_next)

    assert captured_context_id == "failing-req-id"
    assert request_id_context.get(None) is None


async def test_dispatch_sets_active_correlation_id_on_response_header(
    correlation_middleware: CorrelationIdMiddleware,
    make_request: Callable[..., Request],
) -> None:
    """Verifies middleware enforces the active correlation ID on the response.

    Args:
        correlation_middleware: Middleware instance under test.
        make_request: Factory fixture for building ASGI ``Request`` instances.
    """
    request = make_request(headers={"X-Correlation-ID": "canonical-id"})

    async def call_next(_req: Request) -> Response:
        return Response(
            content="ok",
            status_code=200,
            headers={"X-Correlation-ID": "stale-downstream-id"},
        )

    response = await correlation_middleware.dispatch(request, call_next)

    assert response.headers["X-Correlation-ID"] == "canonical-id"
