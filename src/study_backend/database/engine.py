"""Module to store the async engine to connect to the postgresql db with psycopg v3!"""

import logging

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from study_backend.settings import settings


class DbEngine:
    """Manages the lifecycle of the asynchronous SQLAlchemy database engine.

    Attributes:
        async_db_engine: The active SQLAlchemy ``AsyncEngine`` instance, or
            ``None`` if not yet initialized.
        logger: Logger instance used for lifecycle and error reporting.
    """

    def __init__(self, logger: logging.Logger | None = None) -> None:
        """Initializes the DbEngine manager.

        Args:
            logger: Optional logger instance. Defaults to a module-level logger
                if not provided.
        """
        self.async_db_engine: AsyncEngine | None = None
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    def initialize_db_async_engine(self) -> None:
        """Initializes the asynchronous database engine using psycopg v3.

        Reads the connection string from application settings and configures
        the connection pool with pre-ping health checks.

        Raises:
            ValueError: If the ``DATABASE_URL`` setting is missing or empty.
        """
        self.logger.info("Initializing async database engine...")
        if not settings.database_url:
            msg_error: str = "DATABASE_URL environment variable is missing!"
            self.logger.error(msg_error)
            raise ValueError(msg_error)
        async_db_engine: AsyncEngine = create_async_engine(
            settings.database_url,
            pool_size=10,  # number of connections to keep open
            max_overflow=10,  # number of extra connections allowed during spikes
            pool_timeout=30,  # timeout for a connection
            pool_pre_ping=True,  # check if connection is alive
            echo=True,  # for local dev only
        )
        self.async_db_engine = async_db_engine
        self.logger.info("Async database engine initialized successfully.")

    async def shut_db_async_engine_down(self) -> None:
        """Disposes of the asynchronous database engine and closes its connection pool.

        Safely does nothing if the engine has not been initialized.
        """
        if self.async_db_engine:
            self.logger.info("Disposing async database engine connection pool...")
            await self.async_db_engine.dispose()
            self.logger.info("Async database engine disposed successfully.")
