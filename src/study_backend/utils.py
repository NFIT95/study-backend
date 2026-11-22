"""Module to store utils functions!"""

from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection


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
