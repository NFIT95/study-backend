"""Main entrypoint for REST API!"""

import asyncio
import logging

from fastapi import FastAPI, Response, status
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from study_backend.logger import setup_logging
from study_backend.utils import check_postgres, check_redis

setup_logging()

from study_backend.dependencies import lifespan, limiter
from study_backend.middleware import CorrelationIdMiddleware
from study_backend.routers.v1.auth.router import router as auth_router_v1
from study_backend.routers.v1.generic import router as generic_router_v1

app = FastAPI(title="Study Backend API", version="0.1.0", lifespan=lifespan)
app.include_router(generic_router_v1, prefix="/v1")
app.include_router(auth_router_v1, prefix="/v1/auth")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # pyright: ignore[reportArgumentType]
# middlewares are executed in reverse order of how they are added
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(CorrelationIdMiddleware)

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
async def liveness_check() -> dict[str, str]:
    """Checks if the API server is alive. Always returns 200 unless the container is dead.

    Returns:
        dict[str, str]: A JSON object indicating the health status of the API server connectivity.
    """
    return {"status": "alive"}


@app.get(
    "/health/ready",
    status_code=status.HTTP_200_OK,
    summary="Check Postgresql database server health",
    response_description="A JSON object indicating the health status of the Postgresql database server connectivity.",
    operation_id="get_postgresql_database_health",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "Service not ready: PostgreSQL database is unreachable!"
        },
    },
    tags=["Health"],
)
async def readiness_check(
    response: Response,
) -> dict[str, str]:
    """Checks if the API can serve traffic. Fails only if the primary DB is down.

    Args:
        response (Response): The FastAPI Response object to set the status code.

    Returns:
        dict[str, str]: A JSON object indicating the health status of the Postgresql database server connectivity.
    """
    pg_status, redis_status = await asyncio.gather(
        check_postgres(),
        check_redis(),
    )

    if pg_status == "disconnected":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "database": "disconnected", "redis": redis_status}

    if redis_status == "disconnected":
        logger.warning("DEGRADED PERFORMANCE: Redis cache server is unreachable.")

    # not checking for redis as postgresql db is enough
    return {"status": "ready", "database": "connected", "redis": redis_status}
