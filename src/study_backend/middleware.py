"""Module to store a REST API middleware!"""

import logging
import uuid

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware

from study_backend.logger import request_id_context

logger = logging.getLogger(__name__)


class CorrelationIdMiddleware(BaseHTTPMiddleware):  # pylint: disable=too-few-public-methods
    """Injects a unique UUID into the request context for logging!"""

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
