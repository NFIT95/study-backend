"""Main entrypoint for REST API!"""

import asyncio
import logging

from fastapi import Depends, FastAPI, Response, status
from redis.asyncio import Redis
from redis.exceptions import RedisError
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from study_backend.logger import setup_logging

setup_logging()

from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.dependencies import get_db_connection, get_redis_client, lifespan, limiter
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
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "API server unavailable!"},
    },
    tags=["Health", "Infrastructure", "API_Server"],
)
async def liveness_check():
    """Returns 200 immediately. If this fails, the container is dead and must be restarted."""
    return {"status": "alive"}


@app.get(
    "/health/ready",
    status_code=status.HTTP_200_OK,
    summary="Check Postgresql database server health",
    response_description="A JSON object indicating the health status of the Postgresql database server connectivity.",
    operation_id="get_postgresql_database_health",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "API server unavailable!"},
    },
    tags=["Health", "Infrastructure", "Postgresql_database"],
)
async def readiness_check(
    response: Response,
    conn: AsyncConnection = Depends(get_db_connection),
    redis: Redis = Depends(get_redis_client),
):
    """Checks if the API can serve traffic. Fails only if the primary DB is down."""

    async def check_postgres(db_conn: AsyncConnection) -> str:
        """Check if the postgresql database server is reachable!"""
        try:
            await db_conn.execute(text("SELECT 1"))
            postgresql_db_status: str = "connected"
        except OperationalError:
            postgresql_db_status: str = "disconnected"
        return postgresql_db_status

    async def check_redis(redis_client: Redis) -> str:
        """Check if the redis cache server is reachable!"""
        try:
            await redis_client.ping()
            redis_cache_status: str = "connected"
        except RedisError:
            redis_cache_status: str = "disconnected"
        return redis_cache_status

    pg_status, redis_status = await asyncio.gather(check_postgres(conn), check_redis(redis))

    if pg_status == "disconnected":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "not_ready", "database": "disconnected", "redis": redis_status}

    if redis_status == "disconnected":
        logger.warning("DEGRADED PERFORMANCE: Redis cache server is unreachable.")

    # not checking for redis as postgresql db is enough
    return {"status": "ready", "database": "connected", "redis": redis_status}
