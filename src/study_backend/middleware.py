"""Module to store a REST API middleware!"""

import logging
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from study_backend.logger import request_id_context

logger = logging.getLogger(__name__)


class CorrelationIdMiddleware(BaseHTTPMiddleware):  # pylint: disable=too-few-public-methods
    """Propagates or generates a request correlation ID for logging and responses.

    Reads the ``X-Correlation-ID`` header from each incoming request, falling
    back to a newly generated UUID4 string when absent. The ID is bound to
    ``request_id_context`` for the lifetime of the request so downstream logs
    automatically include it, echoed back on the ``X-Correlation-ID`` response
    header, and reset in a ``finally`` block after handling completes.
    """

    async def dispatch(self, request: Request, call_next):
        correlation_id: str = request.headers.get(  # check if upstream proxy already provided an ID
            "X-Correlation-ID", str(uuid.uuid4())
        )
        token = request_id_context.set(correlation_id)  # isolate id for a given async task

        try:
            response = await call_next(request)  # pass request downstream (routers, db, etc)
            response.headers["X-Correlation-ID"] = correlation_id
            return response

        finally:
            request_id_context.reset(token)
