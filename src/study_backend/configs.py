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

    model_config = SettingsConfigDict(env_file=".", env_file_encoding="utf-8", extra="ignore")


settings = DatabaseSettings()
