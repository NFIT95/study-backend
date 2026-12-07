"""Module to store custom and reusable exception handlers for API server!"""

import logging
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from study_backend.middleware import request_id_context

logger = logging.getLogger(__name__)


def _get_correlation_id(request: Request) -> str | None:
    """Return the active correlation ID from context or request headers."""
    return request_id_context.get(None) or request.headers.get("X-Correlation-ID")


def make_exception_handler(
    status_code: int,
    log_prefix: str,
    detail: str | None = None,
    log_traceback: bool = False,
) -> Callable[[Request, Exception], Coroutine[Any, Any, JSONResponse]]:
    """Build a FastAPI exception handler that logs with correlation context and returns JSON."""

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
