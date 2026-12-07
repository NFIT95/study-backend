"""Module to store unit tests for global FastAPI exception handlers."""

import json
import logging
from collections.abc import Awaitable, Callable, Iterator

import pytest
from fastapi import Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from study_backend import exception_handlers as handlers_module
from study_backend.exception_handlers import make_exception_handler

ExceptionHandler = Callable[[Request, Exception], Awaitable[JSONResponse]]


@pytest.fixture(autouse=True)
def reset_request_id_context() -> Iterator[None]:
    """Ensures ``request_id_context`` starts clean and is reset after each test.

    Yields:
        None: Control to the test with ``request_id_context`` set to ``None``.
    """
    token = handlers_module.request_id_context.set(None)
    try:
        yield
    finally:
        handlers_module.request_id_context.reset(token)


def test_get_correlation_id_prefers_context_over_header(
    make_request: Callable[..., Request],
) -> None:
    """Verifies ``request_id_context`` takes precedence over the request header.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
    """
    request = make_request(headers={"X-Correlation-ID": "header-corr-id"})
    token = handlers_module.request_id_context.set("ctx-corr-id")
    try:
        result = handlers_module._get_correlation_id(request)
    finally:
        handlers_module.request_id_context.reset(token)

    assert result == "ctx-corr-id"


@pytest.mark.parametrize(
    ("context_value", "header_name", "expected_id"),
    [
        (None, "X-Correlation-ID", "header-corr-123"),
        ("", "X-Correlation-ID", "header-corr-123"),
        (None, "x-correlation-id", "header-corr-123"),
    ],
)
def test_get_correlation_id_falls_back_to_header(
    make_request: Callable[..., Request],
    context_value: str | None,
    header_name: str,
    expected_id: str,
) -> None:
    """Verifies correlation ID falls back to the request header when context is empty.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        context_value: Empty or ``None`` value set in ``request_id_context``.
        header_name: Header casing variant supplied on the incoming request.
        expected_id: Expected correlation ID resolved from the header.
    """
    request = make_request(headers={header_name: expected_id})
    token = handlers_module.request_id_context.set(context_value)
    try:
        result = handlers_module._get_correlation_id(request)
    finally:
        handlers_module.request_id_context.reset(token)

    assert result == expected_id


def test_get_correlation_id_returns_none_when_absent(
    make_request: Callable[..., Request],
) -> None:
    """Verifies ``None`` is returned when neither context nor header is present.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
    """
    request = make_request()

    assert handlers_module._get_correlation_id(request) is None


@pytest.mark.parametrize(
    ("handler", "exc", "expected_status", "expected_detail", "expected_log_prefix"),
    [
        (
            make_exception_handler(
                status_code=status.HTTP_404_NOT_FOUND,
                log_prefix="Resource not found",
                detail="Table or column not found.",
            ),
            KeyError("oltp.secret_table"),
            status.HTTP_404_NOT_FOUND,
            "Table or column not found.",
            "Resource not found",
        ),
        (
            make_exception_handler(
                status_code=status.HTTP_400_BAD_REQUEST,
                log_prefix="Invalid query",
            ),
            ValueError("Duplicate column names are not allowed."),
            status.HTTP_400_BAD_REQUEST,
            "Duplicate column names are not allowed.",
            "Invalid query",
        ),
        (
            make_exception_handler(
                status_code=status.HTTP_409_CONFLICT,
                log_prefix="Record conflict",
            ),
            ValueError("Unique constraint violated on trades.id."),
            status.HTTP_409_CONFLICT,
            "Unique constraint violated on trades.id.",
            "Record conflict",
        ),
        (
            make_exception_handler(
                status_code=status.HTTP_400_BAD_REQUEST,
                log_prefix="Invalid record data",
            ),
            ValueError("Invalid ISO date format for delivery_date."),
            status.HTTP_400_BAD_REQUEST,
            "Invalid ISO date format for delivery_date.",
            "Invalid record data",
        ),
        (
            make_exception_handler(
                status_code=status.HTTP_404_NOT_FOUND,
                log_prefix="Record not found",
            ),
            LookupError("Trade 42 does not exist."),
            status.HTTP_404_NOT_FOUND,
            "Trade 42 does not exist.",
            "Record not found",
        ),
    ],
)
async def test_warning_exception_handlers_return_expected_response_and_log(
    make_request: Callable[..., Request],
    caplog: pytest.LogCaptureFixture,
    handler: ExceptionHandler,
    exc: Exception,
    expected_status: int,
    expected_detail: str,
    expected_log_prefix: str,
) -> None:
    """Verifies client-error handlers return structured JSON and log a warning.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        caplog: Pytest fixture used to capture emitted log records.
        handler: Exception handler coroutine under test.
        exc: Exception instance passed to the handler.
        expected_status: Expected HTTP status code on the ``JSONResponse``.
        expected_detail: Expected ``detail`` field in the JSON body.
        expected_log_prefix: Expected message prefix in the warning log.
    """
    request = make_request(
        method="POST",
        path="/v1/trades",
        headers={"X-Correlation-ID": "corr-abc-123"},
    )

    with caplog.at_level(logging.WARNING, logger="study_backend.exception_handlers"):
        response = await handler(request, exc)

    assert response.status_code == expected_status
    assert json.loads(response.body) == {
        "detail": expected_detail,
        "correlation_id": "corr-abc-123",
    }
    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.levelno == logging.WARNING
    assert f"[corr-abc-123] {expected_log_prefix} on POST /v1/trades: {exc}" in record.message


async def test_sqlalchemy_error_handler_masks_details_and_logs_traceback(
    make_request: Callable[..., Request],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies DB errors return a safe 500 response and log the full traceback.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        caplog: Pytest fixture used to capture emitted log records.
    """
    request = make_request(method="GET", path="/v1/deliveries")
    token = handlers_module.request_id_context.set("db-corr-999")
    db_exc = OperationalError("SELECT 1", {}, Exception("sensitive postgres detail"))

    db_handler = make_exception_handler(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        log_prefix="Database query failed",
        detail="An internal database error occurred.",
        log_traceback=True,
    )

    try:
        with caplog.at_level(logging.ERROR, logger="study_backend.exception_handlers"):
            try:
                raise db_exc
            except OperationalError as caught_exc:
                response = await db_handler(request, caught_exc)
    finally:
        handlers_module.request_id_context.reset(token)

    assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
    body = json.loads(response.body)
    assert body == {
        "detail": "An internal database error occurred.",
        "correlation_id": "db-corr-999",
    }
    assert "sensitive postgres detail" not in body["detail"]
    assert len(caplog.records) == 1
    record = caplog.records[0]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
    assert record.exc_info[1] is db_exc
    assert "[db-corr-999] Database query failed on GET /v1/deliveries:" in record.message


@pytest.mark.parametrize(
    ("handler", "expected_status"),
    [
        (
            make_exception_handler(
                status_code=status.HTTP_404_NOT_FOUND,
                log_prefix="Resource not found",
                detail="Table or column not found.",
            ),
            status.HTTP_404_NOT_FOUND,
        ),
        (
            make_exception_handler(
                status_code=status.HTTP_400_BAD_REQUEST,
                log_prefix="Invalid query",
            ),
            status.HTTP_400_BAD_REQUEST,
        ),
        (
            make_exception_handler(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                log_prefix="Database query failed",
                detail="An internal database error occurred.",
                log_traceback=True,
            ),
            status.HTTP_500_INTERNAL_SERVER_ERROR,
        ),
    ],
)
async def test_handlers_allow_missing_correlation_id(
    make_request: Callable[..., Request],
    handler: ExceptionHandler,
    expected_status: int,
) -> None:
    """Verifies all handlers succeed with ``correlation_id=None`` when absent.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        handler: Exception handler coroutine under test.
        expected_status: Expected HTTP status code on the ``JSONResponse``.
    """
    request = make_request(method="GET", path="/v1/health")

    response = await handler(request, RuntimeError("boom"))

    assert response.status_code == expected_status
    assert json.loads(response.body)["correlation_id"] is None
