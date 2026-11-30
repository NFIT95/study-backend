"""Module to store the async engine to connect to the postgresql db!"""

import logging

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from study_backend.settings import settings


class DbEngine:
    def __init__(self, logger: logging.Logger | None = None) -> None:
        self.async_db_engine: AsyncEngine | None = None
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    def initialize_db_async_engine(self) -> None:
        """Initialize db async engine!"""
        self.logger.info("Initializing async database engine...")
        if not settings.database_url:
            msg_error: str = "DATABASE_URL environment variable is missing!"
            self.logger.error(msg_error)
            raise ValueError(msg_error)
        async_db_engine: AsyncEngine = create_async_engine(
            settings.database_url,
            pool_size=20,  # number of connections to keep open
            max_overflow=10,  # number of extra connections allowed during spikes
            pool_timeout=30,  # timeout for a connection
            pool_pre_ping=True,  # check if connection is alive
            echo=True,  # for local dev only
        )
        self.async_db_engine = async_db_engine
        self.logger.info("Async database engine initialized successfully.")

    async def shut_db_async_engine_down(self) -> None:
        """Closes connection to db!"""
        if self.async_db_engine:
            self.logger.info("Disposing async database engine connection pool...")
            await self.async_db_engine.dispose()
            self.logger.info("Async database engine disposed successfully.")
