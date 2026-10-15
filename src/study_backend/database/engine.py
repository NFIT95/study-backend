"""Module to store the async engine to connect to the postgresql db!"""

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from study_backend.configs import settings


class DbEngine:
    def __init__(self):
        self.async_db_engine = None

    def initialize_db_async_engine(self):
        """Initialize db async engine!"""
        if not settings.database_url:
            msg_error: str = "DATABASE_URL environment variable is missing!"
            raise ValueError(msg_error)
        async_db_engine: AsyncEngine = create_async_engine(
            settings.database_url,
            echo=True,  # for local dev only
        )
        self.async_db_engine = async_db_engine

    async def shut_db_async_engine_down(self):
        """Closes connection to db!"""
        if self.async_db_engine:
            await self.async_db_engine.dispose()
