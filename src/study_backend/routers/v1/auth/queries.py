"""Module to store auth focused async queries for database workloads!"""

import logging
from typing import Any, Literal
from uuid import UUID

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import Label, MetaData, Table, select
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.policies import db_retry_policy
from study_backend.routers.v1.auth.configs import AUTH_COLUMNS
from study_backend.routers.v1.auth.schemas import UserInDB
from study_backend.routers.v1.auth.utils import generate_cache_key


class AuthQueryService:
    """Handles read-through cached database queries for user authentication.

    Attributes:
        connection: Active asynchronous SQLAlchemy database connection.
        redis_client: Redis client used for caching authentication user records.
        metadata: SQLAlchemy ``MetaData`` registry containing table definitions.
        auth_columns: Tuple of column names selected from ``oltp.users``.
        logger: Logger instance used for cache hit/miss and error reporting.
    """

    def __init__(  # pylint: disable=too-many-positional-arguments
        self,
        connection: AsyncConnection,
        redis_client: Redis,
        metadata: MetaData,
        auth_columns: tuple[str, ...] = AUTH_COLUMNS,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initializes the AuthQueryService.

        Args:
            connection: Active asynchronous SQLAlchemy database connection.
            redis_client: Redis client used for caching user records.
            metadata: SQLAlchemy ``MetaData`` registry containing ``oltp.users``.
            auth_columns: Tuple of column names to fetch from ``oltp.users``.
                Defaults to ``AUTH_COLUMNS``.
            logger: Optional logger instance. Defaults to a module-level logger
                if not provided.
        """
        self.connection: AsyncConnection = connection
        self.redis_client: Redis = redis_client
        self.metadata: MetaData = metadata
        self.auth_columns: tuple[str, ...] = auth_columns
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    @db_retry_policy
    async def _fetch_user(
        self,
        filter_col: Literal["username", "user_uuid"],
        value: str | UUID,
    ) -> UserInDB | None:
        """Fetches a user record using a read-through Redis cache over PostgreSQL.

        Checks Redis first; on a cache miss or read failure, queries
        ``oltp.users`` and populates the cache with a 300-second TTL.

        Args:
            filter_col: The column in ``oltp.users`` to filter by (``"username"``
                or ``"user_uuid"``).
            value: The username string or user ``UUID`` to look up.

        Returns:
            A ``UserInDB`` model if a matching user exists, or ``None`` if not
            found.
        """
        cache_key: str = generate_cache_key(filter_col, value)

        try:
            cached_data = await self.redis_client.get(cache_key)
            if cached_data:
                self.logger.info("CACHE HIT: retrieved auth user by %s", filter_col)
                return UserInDB.model_validate_json(cached_data)
            self.logger.info("CACHE MISS: no auth user found in cache by %s", filter_col)
        except (RedisError, ValidationError, ValueError) as e:
            self.logger.warning("Redis cache read failed, falling back to DB: %s", e)

        table: Table = self.metadata.tables["oltp.users"]
        cols_to_select: list[Label[Any]] = [
            table.c[col].label(f"users_{col}") for col in self.auth_columns
        ]
        query = select(*cols_to_select).where(table.c[filter_col] == value)
        result = await self.connection.execute(query)
        row = result.mappings().first()
        if not row:
            return None
        self.logger.info("CACHE MISS: retrieved user auth data from PostgreSQL!")

        user_record = UserInDB(
            user_uuid=row["users_user_uuid"],
            username=row["users_username"],
            hashed_password=row["users_hashed_password"],
            is_active=row["users_is_active"],
            created_at=row["users_created_at"],
        )

        try:
            await self.redis_client.setex(
                name=cache_key, time=300, value=user_record.model_dump_json()
            )
        except RedisError as e:
            self.logger.warning("Redis cache write failed, ignoring: %s", e)

        return user_record

    async def get_user_by_username(self, username: str) -> UserInDB | None:
        """Fetches an authentication user record by username.

        Args:
            username: The unique login name or email address of the user.

        Returns:
            A ``UserInDB`` instance if found, or ``None`` otherwise.
        """
        return await self._fetch_user("username", username)

    async def get_user_by_uuid(self, user_uuid: UUID) -> UserInDB | None:
        """Fetches an authentication user record by UUID.

        Args:
            user_uuid: The external ``UUID`` identifying the user.

        Returns:
            A ``UserInDB`` instance if found, or ``None`` otherwise.
        """
        return await self._fetch_user("user_uuid", user_uuid)
