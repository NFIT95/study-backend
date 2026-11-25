"""Module to store global configs for database workloads!"""

from typing import TypedDict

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


class RedisTLSKwargs(TypedDict, total=False):
    ssl_cert_reqs: str
    ssl_ca_certs: str
    ssl_certfile: str
    ssl_keyfile: str


class DatabaseSettings(BaseSettings):
    """Settings for REST API databases!"""

    database_url: str | None = Field(default=None, alias="DATABASE_URL")

    auth_redis_cache_url: str = Field(default="redis://redis:6379/0", alias="AUTH_REDIS_CACHE_URL")
    non_auth_redis_cache_url: str = Field(
        default="redis://redis:6379/1", alias="NON_AUTH_REDIS_CACHE_URL"
    )
    rate_limit_redis_cache_url: str = Field(
        default="redis://redis:6379/2", alias="RATE_LIMIT_REDIS_CACHE_URL"
    )

    redis_ca_cert: str | None = Field(default=None, alias="REDIS_CA_CERT")
    redis_client_cert: str | None = Field(default=None, alias="REDIS_CLIENT_CERT")
    redis_client_key: str | None = Field(default=None, alias="REDIS_CLIENT_KEY")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    def redis_tls_kwargs(self, url: str) -> RedisTLSKwargs:
        """Return SSL/mTLS kwargs only when the URL uses rediss://."""
        if not url.startswith("rediss://"):
            return {}

        tls_kwargs: RedisTLSKwargs = {"ssl_cert_reqs": "required"}
        if self.redis_ca_cert:
            tls_kwargs["ssl_ca_certs"] = self.redis_ca_cert
        if self.redis_client_cert:
            tls_kwargs["ssl_certfile"] = self.redis_client_cert
        if self.redis_client_key:
            tls_kwargs["ssl_keyfile"] = self.redis_client_key
        return tls_kwargs


class AuthSettings(BaseSettings):
    """REST API Auth settings!"""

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
