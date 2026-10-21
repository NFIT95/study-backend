"""Module to store API dependencies!"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from slowapi import Limiter
from slowapi.util import get_remote_address
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.database.engine import DbEngine
from study_backend.database.queries import QueryService
from study_backend.models import metadata

db_engine = DbEngine()
limiter = Limiter(key_func=get_remote_address, default_limits=["1000/day", "100/minute"])


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ARG001
    """Manages the startup and shutdown lifecycle of the FastAPI app."""
    db_engine.initialize_db_async_engine()
    yield
    await db_engine.shut_db_async_engine_down()


async def get_db_connection() -> AsyncGenerator[AsyncConnection]:
    """Yields a database connection for the lifetime of a single request."""
    if db_engine.async_db_engine is None:
        error_msg: str = "Database engine is not initialized"
        raise RuntimeError(error_msg)

    async with db_engine.async_db_engine.connect() as conn:
        yield conn


async def get_query_service(
    connection: AsyncConnection = Depends(get_db_connection),
) -> QueryService:
    """Injects the active connection and global metadata into the QueryService."""
    return QueryService(connection=connection, metadata=metadata)
