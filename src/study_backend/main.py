"""Main entrypoint for REST API!"""

from fastapi import FastAPI
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from study_backend.logger import setup_logging

setup_logging()

from study_backend.dependencies import limiter
from study_backend.middleware import CorrelationIdMiddleware
from study_backend.routers.v1.generic import router as generic_router_v1

app = FastAPI(title="Study Backend API", version="0.1.0")
app.include_router(generic_router_v1, prefix="/v1")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # pyright: ignore[reportArgumentType]
app.add_middleware(CorrelationIdMiddleware)
app.add_middleware(SlowAPIMiddleware)


@app.get("/")
async def root():
    return {"message": "Welcome to the Study Backend API. The server is running!"}


@app.get("/health")
async def health_check():
    return {"status": "healthy", "database": "Not connected yet"}
