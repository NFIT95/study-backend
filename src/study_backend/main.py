"""Main entrypoint for REST API!"""

import asyncio
import logging
from typing import Annotated

from fastapi import Depends, FastAPI, Response, status
from redis.asyncio import Redis
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy.exc import SQLAlchemyError

from study_backend.dependencies import (
    get_auth_redis_cache_client,
    get_non_auth_redis_cache_client,
    lifespan,
    limiter,
)
from study_backend.exception_handlers import make_exception_handler
from study_backend.exceptions import (
    InvalidQueryError,
    InvalidRecordDataError,
    RecordConflictError,
    RecordNotFoundError,
    ResourceNotFoundError,
)
from study_backend.logger import setup_logging
from study_backend.middleware import CorrelationIdMiddleware
from study_backend.routers.v1.auth.router import router as router_auth_v1
from study_backend.routers.v1.router_generic import router as router_generic_v1
from study_backend.routers.v1.router_trades import router as router_trades_v1
from study_backend.utils import (
    check_postgres,
    check_redis,
)

setup_logging()

logger = logging.getLogger(__name__)

app = FastAPI(title="Study Backend API", version="0.1.0", lifespan=lifespan)
app.include_router(router_generic_v1, prefix="/v1")
app.include_router(router_trades_v1, prefix="/v1")
app.include_router(router_auth_v1, prefix="/v1/auth")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # pyright: ignore[reportArgumentType]
# middlewares are executed in reverse order of how they are added
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(CorrelationIdMiddleware)
# register global HTTP error handling
app.add_exception_handler(
    ResourceNotFoundError,
    make_exception_handler(
        status_code=status.HTTP_404_NOT_FOUND,
        log_prefix="Resource not found",
        detail="Table or column not found.",
    ),
)
app.add_exception_handler(
    InvalidQueryError,
    make_exception_handler(
        status_code=status.HTTP_400_BAD_REQUEST,
        log_prefix="Invalid query",
    ),
)
app.add_exception_handler(
    SQLAlchemyError,
    make_exception_handler(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        log_prefix="Database query failed",
        detail="An internal database error occurred.",
        log_traceback=True,
    ),
)
app.add_exception_handler(
    RecordConflictError,
    make_exception_handler(
        status_code=status.HTTP_409_CONFLICT,
        log_prefix="Record conflict",
    ),
)
app.add_exception_handler(
    InvalidRecordDataError,
    make_exception_handler(
        status_code=status.HTTP_400_BAD_REQUEST,
        log_prefix="Invalid record data",
    ),
)
app.add_exception_handler(
    RecordNotFoundError,
    make_exception_handler(
        status_code=status.HTTP_404_NOT_FOUND,
        log_prefix="Record not found",
    ),
)


@app.get("/")
async def root():
    return {"message": "Welcome to the Study Backend API. The server is running!"}


@app.get(
    "/health/live",
    status_code=status.HTTP_200_OK,
    summary="Check API server health",
    response_description="A JSON object indicating the health status of the API server connectivity.",
    operation_id="get_api_server_health",
    tags=["Health"],
)
@limiter.exempt
async def liveness_check() -> dict[str, str]:
    """Checks if the API server is alive. Always returns 200 unless the container is dead.

    Returns:
        dict[str, str]: A JSON object indicating the health status of the API server connectivity.
    """
    return {"status": "alive"}


@app.get(
    "/health/ready",
    status_code=status.HTTP_200_OK,
    summary="Check Postgresql database and Redis Cache server health",
    response_description="A JSON object indicating the health status of the Postgresql database and Redis Cache server connectivity.",
    operation_id="get_postgresql_database_and_redis_cache_servers_health",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "Service not ready: PostgreSQL database server is unreachable!"
        },
    },
    tags=["Health"],
)
@limiter.exempt
async def readiness_check(
    response: Response,
    auth_redis_cache_client: Annotated[Redis | None, Depends(get_auth_redis_cache_client)],
    non_auth_redis_cache_client: Annotated[Redis | None, Depends(get_non_auth_redis_cache_client)],
) -> dict[str, str]:
    """Checks if the API can serve traffic.

    Returns ``503 Service Unavailable`` if PostgreSQL is unreachable. Because
    Redis is treated as a soft dependency, returns ``200 OK`` with
    ``status="degraded"`` when PostgreSQL is reachable but Redis is not.

    Args:
        response: The FastAPI Response object to set the status code.
        auth_redis_cache_client: Active Redis client for auth caching, or
            ``None`` if unavailable.
        non_auth_redis_cache_client: Active Redis client for query caching, or
            ``None`` if unavailable.

    Returns:
        A dictionary containing the overall readiness status (``"ready"``,
        ``"degraded"``, or ``"not_ready"``) along with PostgreSQL and Redis
        connectivity states.
    """
    pg_status, redis_status = await asyncio.gather(
        check_postgres(),
        check_redis(auth_redis_cache_client, non_auth_redis_cache_client),
    )

    if pg_status != "connected":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "database": pg_status, "redis": redis_status}

    if redis_status != "connected":
        return {"status": "degraded", "database": pg_status, "redis": redis_status}

    return {"status": "ready", "database": "connected", "redis": "connected"}
