"""Module to store auth focused async queries for database workloads!"""

import logging
from typing import Literal
from uuid import UUID

from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import MetaData, Table, select
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.policies import db_retry_policy
from study_backend.routers.v1.auth.configs import AUTH_COLUMNS
from study_backend.routers.v1.auth.schemas import UserInDB


class AuthQueryService:
    """Service class handling database queries specifically for authentication!"""

    def __init__(  # pylint: disable=too-many-positional-arguments
        self,
        connection: AsyncConnection,
        redis_client: Redis,
        metadata: MetaData,
        auth_columns: tuple[str, ...] = AUTH_COLUMNS,
        logger: logging.Logger | None = None,
    ) -> None:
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
        use_cache: bool,
    ) -> UserInDB | None:
        cache_key = f"auth:users:{filter_col}:{value}"

        if use_cache:
            try:
                cached_data = await self.redis_client.get(cache_key)
                if cached_data:
                    self.logger.info("CACHE HIT: retrieved auth user by %s", filter_col)
                    return UserInDB.model_validate_json(cached_data)
                self.logger.info("CACHE MISS: no auth user found in cache by %s", filter_col)
            except (RedisError, ValidationError, ValueError) as e:
                self.logger.warning("Redis cache read failed, falling back to DB: %s", e)

        table: Table = self.metadata.tables["oltp.users"]
        cols_to_select = [table.c[col].label(f"users_{col}") for col in self.auth_columns]
        query = select(*cols_to_select).where(table.c[filter_col] == value)

        result = await self.connection.execute(query)
        row = result.mappings().first()
        if not row:
            return None

        user_record = UserInDB(
            user_uuid=row["users_user_uuid"],
            username=row["users_username"],
            hashed_password=row["users_hashed_password"],
            is_active=row["users_is_active"],
            created_at=row["users_created_at"],
        )

        if use_cache:
            try:
                await self.redis_client.setex(
                    name=cache_key, time=300, value=user_record.model_dump_json()
                )
            except RedisError as e:
                self.logger.warning("Redis cache write failed, ignoring: %s", e)

        return user_record

    async def get_user_by_username(self, username: str) -> UserInDB | None:
        """Fetch a user by username (always hits DB so password changes apply immediately)."""
        return await self._fetch_user("username", username, use_cache=False)

    async def get_user_by_uuid(self, user_uuid: UUID) -> UserInDB | None:
        """Fetch a user by UUID (cached in Redis for fast per-request auth checks)."""
        return await self._fetch_user("user_uuid", user_uuid, use_cache=True)
