"""Module to store global configs for database workloads!"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import MetaData

SQL_ALCHEMY_NAMING_CONVENTIONS: dict[str, str] = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata: MetaData = MetaData(naming_convention=SQL_ALCHEMY_NAMING_CONVENTIONS)


class DatabaseSettings(BaseSettings):
    """Database configuration settings managed by Pydantic."""

    database_url: str | None = Field(
        default=None, description="The PostgreSQL database connection string.", alias="DATABASE_URL"
    )

    redis_url: str | None = Field(
        default=None, description="The Redis connection string.", alias="REDIS_URL"
    )

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


class AuthSettings(BaseSettings):
    """REST API Auth settings managed by Pydantic."""

    jwt_secret_key: str = Field(
        default="strange_key",
        description="The REST API endpoints JWT secrey key.",
        alias="JWT_SECRET_KEY",
    )

    jwt_algorithm: str = Field(
        default="HS256",
        description="The JWT encrypting algorithm.",
        alias="JWT_ALGORITHM",
    )


settings = DatabaseSettings()
auth_settings = AuthSettings()
