"""Module to store reusable FastAPI exception handlers with correlation ID logging."""

import logging
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from study_backend.middleware import request_id_context

logger = logging.getLogger(__name__)


def _get_correlation_id(request: Request) -> str | None:
    """Returns the active correlation ID from context or request headers.

    Args:
        request: Incoming FastAPI request object.

    Returns:
        The correlation ID string from ``request_id_context`` or the
        ``X-Correlation-ID`` header, or ``None`` if neither is set.
    """
    return request_id_context.get(None) or request.headers.get("X-Correlation-ID")


def make_exception_handler(
    status_code: int,
    log_prefix: str,
    detail: str | None = None,
    log_traceback: bool = False,
) -> Callable[[Request, Exception], Coroutine[Any, Any, JSONResponse]]:
    """Builds a FastAPI exception handler that logs with correlation context.

    Args:
        status_code: HTTP status code to return in the JSON response.
        log_prefix: Prefix string included in the log message.
        detail: Optional static error detail message. Defaults to ``str(exc)``
            when ``None``.
        log_traceback: Whether to log the full exception traceback via
            ``logger.exception`` instead of ``logger.warning``. Defaults to
            ``False``.

    Returns:
        An asynchronous FastAPI exception handler coroutine function that logs
        the error and returns a ``JSONResponse`` containing ``detail`` and
        ``correlation_id``.
    """

    async def _handler(request: Request, exc: Exception) -> JSONResponse:
        correlation_id = _get_correlation_id(request)
        log_fn = logger.exception if log_traceback else logger.warning
        log_fn(
            "[%s] %s on %s %s: %s",
            correlation_id,
            log_prefix,
            request.method,
            request.url.path,
            exc,
        )
        return JSONResponse(
            status_code=status_code,
            content={
                "detail": detail if detail is not None else str(exc),
                "correlation_id": correlation_id,
            },
        )

    return _handler
