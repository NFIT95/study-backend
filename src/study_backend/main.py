"""Main entrypoint for REST API!"""

import asyncio
import logging
from typing import Annotated

from fastapi import Depends, FastAPI, Response, status
from redis.asyncio import Redis
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from study_backend.logger import setup_logging
from study_backend.utils import (
    check_postgres,
    check_redis,
)

setup_logging()

from sqlalchemy.exc import SQLAlchemyError

from study_backend.dependencies import (
    get_auth_redis_cache_client,
    get_non_auth_redis_cache_client,
    lifespan,
    limiter,
)
from study_backend.exception_handlers import (
    invalid_query_handler,
    invalid_record_data_handler,
    record_conflict_handler,
    record_not_found_handler,
    resource_not_found_handler,
    sqlalchemy_error_handler,
)
from study_backend.exceptions import (
    InvalidQueryError,
    InvalidRecordDataError,
    RecordConflictError,
    RecordNotFoundError,
    ResourceNotFoundError,
)
from study_backend.middleware import CorrelationIdMiddleware
from study_backend.routers.v1.auth.router import router as router_auth_v1
from study_backend.routers.v1.router_generic import router as router_generic_v1
from study_backend.routers.v1.router_trades import router as router_trades_1

app = FastAPI(title="Study Backend API", version="0.1.0", lifespan=lifespan)
app.include_router(router_generic_v1, prefix="/v1")
app.include_router(router_trades_1, prefix="/v1")
app.include_router(router_auth_v1, prefix="/v1/auth")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # pyright: ignore[reportArgumentType]
# middlewares are executed in reverse order of how they are added
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(CorrelationIdMiddleware)
# register global HTTP error handling
app.add_exception_handler(ResourceNotFoundError, resource_not_found_handler)
app.add_exception_handler(InvalidQueryError, invalid_query_handler)
app.add_exception_handler(SQLAlchemyError, sqlalchemy_error_handler)
app.add_exception_handler(RecordConflictError, record_conflict_handler)
app.add_exception_handler(InvalidRecordDataError, invalid_record_data_handler)
app.add_exception_handler(RecordNotFoundError, record_not_found_handler)

logger = logging.getLogger(__name__)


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
            "description": "Service not ready: PostgreSQL database and/or Redis server is unreachable!"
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
    """Checks if the API can serve traffic. Fails if either the Postgresql database server or the Redis cache server is unreachable.

    Args:
        response (Response): The FastAPI Response object to set the status code.

    Returns:
        dict[str, str]: A JSON object indicating the health status of the Postgresql database and of the Redis cache server connectivity.
    """
    pg_status, redis_status = await asyncio.gather(
        check_postgres(),
        check_redis(auth_redis_cache_client, non_auth_redis_cache_client),
    )

    if pg_status == "disconnected" or redis_status == "disconnected":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "database": pg_status, "redis": redis_status}

    return {"status": "ready", "database": "connected", "redis": "connected"}
