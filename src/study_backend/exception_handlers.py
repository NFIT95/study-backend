"""Module to store custom and reusable exception handlers for API server!"""

import logging

from fastapi import Request, status
from fastapi.responses import JSONResponse

from study_backend.middleware import request_id_context

logger = logging.getLogger(__name__)


def _get_correlation_id(request: Request) -> str | None:
    """Return the active correlation ID from context or request headers."""
    return request_id_context.get(None) or request.headers.get("X-Correlation-ID")


async def resource_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return 404 for missing tables, columns, or domain resources."""
    correlation_id = _get_correlation_id(request)
    logger.warning(
        "[%s] Resource not found on %s %s: %s",
        correlation_id,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": "Table or column not found.", "correlation_id": correlation_id},
    )


async def invalid_query_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return 400 for domain-level query validation errors."""
    correlation_id = _get_correlation_id(request)
    logger.warning(
        "[%s] Invalid query on %s %s: %s",
        correlation_id,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc), "correlation_id": correlation_id},
    )


async def sqlalchemy_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log full DB traceback internally and return a safe 500 to the client."""
    correlation_id = _get_correlation_id(request)
    logger.exception(
        "[%s] Database query failed on %s %s: %s",
        correlation_id,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "An internal database error occurred.",
            "correlation_id": correlation_id,
        },
    )


async def record_conflict_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return 409 for database unique or foreign-key constraint violations."""
    correlation_id = _get_correlation_id(request)
    logger.warning(
        "[%s] Record conflict on %s %s: %s",
        correlation_id,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content={"detail": str(exc), "correlation_id": correlation_id},
    )


async def invalid_record_data_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return 400 for invalid record column types or value formats."""
    correlation_id = _get_correlation_id(request)
    logger.warning(
        "[%s] Invalid record data on %s %s: %s",
        correlation_id,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": str(exc), "correlation_id": correlation_id},
    )


async def record_not_found_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return 404 for requests targeting non-existent records."""
    correlation_id = _get_correlation_id(request)
    logger.warning(
        "[%s] Record not found on %s %s: %s",
        correlation_id,
        request.method,
        request.url.path,
        exc,
    )
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": str(exc), "correlation_id": correlation_id},
    )
