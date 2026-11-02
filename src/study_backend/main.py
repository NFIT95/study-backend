"""Main entrypoint for REST API!"""

import logging

from fastapi import Depends, FastAPI, Response, status
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from study_backend.logger import setup_logging

setup_logging()

from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.dependencies import get_db_connection, lifespan, limiter
from study_backend.middleware import CorrelationIdMiddleware
from study_backend.routers.v1.generic import router as generic_router_v1

app = FastAPI(title="Study Backend API", version="0.1.0", lifespan=lifespan)
app.include_router(generic_router_v1, prefix="/v1")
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
    "/health",
    status_code=status.HTTP_200_OK,
    summary="Check API and database health",
    response_description="A JSON object indicating the health status of the API and database connectivity.",
    operation_id="get_system_health",
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "description": "Service unavailable due to database disconnection."
        },
    },
)
async def health_check(response: Response, conn: AsyncConnection = Depends(get_db_connection)):
    try:
        await conn.execute(text("SELECT 1"))
        return {"status": "healthy", "database": "connected"}
    except OperationalError:
        logger.exception("Database operational error during health check.")
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unhealthy", "database": "disconnected"}
