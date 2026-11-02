"""Module to store auth focused async queries for database workloads!"""

import logging
from typing import Any

import orjson
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import MetaData, Table, select
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.database.utils import QueryMetadataInputsChecker
from study_backend.policies import db_retry_policy


class AuthQueryService:  # pylint: disable=too-few-public-methods
    """Service class handling database queries specifically for authentication!"""

    def __init__(
        self,
        connection: AsyncConnection,
        redis_client: Redis,
        metadata: MetaData,
        logger: logging.Logger | None = None,
    ) -> None:
        self.connection: AsyncConnection = connection
        self.redis_client: Redis = redis_client
        self.metadata: MetaData = metadata
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    @db_retry_policy
    async def get_user_by_username(
        self,
        username: str,
        select_cols: list[str] | None = None,
    ) -> dict[str, Any] | None:
        """Fetch a single user by username, utilizing Redis caching."""
        if select_cols is None:
            select_cols = ["id", "username", "hashed_password", "is_active"]

        sorted_cols = ",".join(sorted(select_cols))
        cache_key = f"auth:users:username:{username}:cols:{sorted_cols}"

        try:
            cached_data = await self.redis_client.get(cache_key)
            if cached_data:
                self.logger.info("CACHE HIT: retrieved auth user %s from Redis", username)
                return orjson.loads(cached_data)
        except RedisError as e:
            self.logger.warning("Redis cache read failed, falling back to DB: %s", e)

        query_metadata_inputs_checker = QueryMetadataInputsChecker(
            self.metadata, ["users"], [select_cols]
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()

        table: Table = self.metadata.tables["users"]
        cols_to_select = [
            table.c[col_to_select].label(f"users_{col_to_select}") for col_to_select in select_cols
        ]

        query = select(*cols_to_select).where(table.c.username == username)

        result = await self.connection.execute(query)
        row = result.mappings().first()

        if not row:
            return None

        user_record = dict(row)
        self.logger.info("CACHE MISS: retrieved auth user %s from PostgreSQL", username)

        try:
            await self.redis_client.setex(
                name=cache_key, time=300, value=orjson.dumps(user_record).decode("utf-8")
            )
        except RedisError as e:
            self.logger.warning("Redis cache write failed, ignoring: %s", e)

        return user_record
