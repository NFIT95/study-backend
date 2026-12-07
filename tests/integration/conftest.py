"""Module to store shared Docker, PostgreSQL, Redis, and FastAPI fixtures for integration tests."""

import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx
import psycopg
import pytest
import redis as sync_redis
import sqlalchemy as sa
from limits.storage import storage_from_string
from limits.strategies import STRATEGIES
from redis.asyncio import Redis as AsyncRedis

from study_backend.database.seeder import DatabaseSeeder
from study_backend.dependencies import lifespan, limiter
from study_backend.main import app
from study_backend.settings import settings

REPO_ROOT = Path(__file__).resolve().parents[2]
CERTS_DIR = REPO_ROOT / "certs"
DATA_DIR = REPO_ROOT / "data"

SEEDED_ACTIVE_USER = ("trader.alice@studybackend.dev", "TraderPass123!")
SEEDED_INACTIVE_USER = ("inactive.dave@studybackend.dev", "InactivePass123!")


@dataclass(frozen=True)
class IntegrationConfig:
    """Connection URLs and TLS paths for the ephemeral Docker test services."""

    docker_ip: str
    pg_port: int
    redis_port: int
    app_db_url: str
    migrator_db_url: str
    auth_redis_url: str
    non_auth_redis_url: str
    rate_limit_redis_url: str
    admin_redis_urls: dict[int, str]
    ca_cert: str
    client_cert: str
    client_key: str

    def redis_tls_kwargs(self) -> dict[str, str]:
        """Return mTLS keyword arguments for Redis clients.

        Returns:
            dict[str, str]: SSL/mTLS connection keyword arguments for ``redis-py``.
        """
        return {
            "ssl_cert_reqs": "required",
            "ssl_ca_certs": self.ca_cert,
            "ssl_certfile": self.client_cert,
            "ssl_keyfile": self.client_key,
        }


def _load_env_vars() -> dict[str, str]:
    """Load key/value pairs from ``.env`` with process environment overrides.

    Returns:
        dict[str, str]: Merged environment variables dictionary.
    """
    env_values: dict[str, str] = {}
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            env_values[key.strip()] = value.strip().strip('"').strip("'")
    env_values.update(os.environ)
    return env_values


def _require_env(env_values: dict[str, str], name: str) -> str:
    """Return a required environment variable or fail fast with a clear message.

    Args:
        env_values: Dictionary of loaded environment variables.
        name: Required environment variable name.

    Returns:
        str: Non-empty environment variable value.

    Raises:
        RuntimeError: If the variable is missing or empty.
    """
    value = env_values.get(name)
    if not value:
        error_msg = f"Required environment variable '{name}' is not set in .env or environment."
        raise RuntimeError(error_msg)
    return value


def _build_pg_url(
    *,
    user: str,
    password: str,
    host: str,
    port: int,
    database: str,
    ca_cert: str,
) -> str:
    """Build a TLS-enforced SQLAlchemy psycopg v3 connection string.

    Args:
        user: PostgreSQL role name.
        password: Role password.
        host: Hostname or IP address of the PostgreSQL container.
        port: Published host port for PostgreSQL.
        database: Target database name.
        ca_cert: Filesystem path to the CA certificate.

    Returns:
        str: SQLAlchemy psycopg v3 connection URL configured with ``verify-ca``.
    """
    encoded_pwd = quote(password, safe="")
    encoded_ca = quote(ca_cert, safe="/:\\")
    return (
        f"postgresql+psycopg://{user}:{encoded_pwd}@{host}:{port}/{database}"
        f"?sslmode=verify-ca&sslrootcert={encoded_ca}"
    )


def _build_redis_url(*, user: str, password: str, host: str, port: int, db: int) -> str:
    """Build a TLS ``rediss://`` URL for a specific ACL user and logical database.

    Args:
        user: Redis ACL username.
        password: Redis ACL password.
        host: Hostname or IP address of the Redis container.
        port: Published host port for Redis.
        db: Logical Redis database index.

    Returns:
        str: Formatted ``rediss://`` connection URL.
    """
    encoded_pwd = quote(password, safe="")
    return f"rediss://{user}:{encoded_pwd}@{host}:{port}/{db}"


def _is_postgres_ready(
    *,
    user: str,
    password: str,
    host: str,
    port: int,
    database: str,
    ca_cert: str,
) -> bool:
    """Check whether PostgreSQL accepts TLS logins for the initialized migrator role.

    Args:
        user: PostgreSQL role name to authenticate as.
        password: Password for the role.
        host: Hostname or IP address of the PostgreSQL container.
        port: Published host port for PostgreSQL.
        database: Target database name.
        ca_cert: Filesystem path to the CA certificate.

    Returns:
        bool: ``True`` when a TLS connection succeeds and returns ``1``; otherwise ``False``.
    """
    try:
        with (
            psycopg.connect(
                host=host,
                port=port,
                dbname=database,
                user=user,
                password=password,
                sslmode="verify-ca",
                sslrootcert=ca_cert,
                connect_timeout=2,
            ) as conn,
            conn.cursor() as cur,
        ):
            cur.execute("SELECT 1")
            return cur.fetchone() == (1,)
    except (psycopg.Error, OSError):
        return False


def _is_redis_ready(url: str, tls_kwargs: dict[str, str]) -> bool:
    """Check whether Redis responds to PING over mTLS as ``admin``.

    Args:
        url: Redis connection URL for the ``admin`` ACL account.
        tls_kwargs: mTLS connection options.

    Returns:
        bool: ``True`` when Redis replies to ``PING``; otherwise ``False``.
    """
    client = sync_redis.Redis.from_url(
        url,
        socket_connect_timeout=2,
        socket_timeout=2,
        **tls_kwargs,
    )
    try:
        return bool(client.ping())
    except (sync_redis.RedisError, OSError):
        return False
    finally:
        client.close()


def _rebind_rate_limiter(rate_limit_redis_url: str, tls_kwargs: dict[str, str]) -> None:
    """Point SlowAPI's module-level ``limiter`` at the ephemeral test Redis DB.

    Args:
        rate_limit_redis_url: Ephemeral Redis DB 2 URL for the ``rate_limiter`` user.
        tls_kwargs: mTLS connection options for Redis.
    """
    storage_options: dict[str, Any] = {
        "socket_connect_timeout": 1,
        "socket_timeout": 1,
        **tls_kwargs,
    }
    limiter._storage_uri = rate_limit_redis_url
    limiter._storage_options = storage_options
    limiter._storage = storage_from_string(rate_limit_redis_url, **storage_options)
    strategy = limiter._strategy or limiter.get_app_config("RATELIMIT_STRATEGY", "fixed-window")
    limiter._limiter = STRATEGIES[strategy](limiter._storage)
    limiter._storage_dead = False
    fallback_storage = getattr(limiter, "_fallback_storage", None)
    if fallback_storage is not None:
        fallback_storage.reset()


@pytest.fixture(scope="session")
def docker_compose_file() -> list[str]:
    """Provide base and test Compose files so pytest-docker starts only ``db`` and ``redis``.

    Returns:
        list[str]: Ordered Compose file paths for ``pytest-docker``.
    """
    return [
        str(REPO_ROOT / "docker-compose.yml"),
        str(REPO_ROOT / "docker-compose.test.yml"),
    ]


@pytest.fixture(scope="session")
def integration_config(docker_ip: str, docker_services: Any) -> Iterator[IntegrationConfig]:
    """Wait for Docker PostgreSQL and Redis, rebind app settings and limiter, then restore.

    Args:
        docker_ip: Host IP provided by ``pytest-docker``.
        docker_services: Service manager provided by ``pytest-docker``.

    Yields:
        IntegrationConfig: Connection details for the running ephemeral services.
    """
    env_values = _load_env_vars()
    pg_db = _require_env(env_values, "POSTGRES_DB")
    pg_migrator_pwd = _require_env(env_values, "POSTGRES_MIGRATOR_PASSWORD")
    pg_app_pwd = _require_env(env_values, "POSTGRES_APP_PASSWORD")
    redis_cache_pwd = _require_env(env_values, "REDIS_CACHE_PASSWORD")
    redis_rl_pwd = _require_env(env_values, "REDIS_RATE_LIMIT_PASSWORD")
    redis_admin_pwd = _require_env(env_values, "REDIS_ADMIN_PASSWORD")

    ca_cert = str((CERTS_DIR / "ca.crt").resolve())
    client_cert = str((CERTS_DIR / "client.crt").resolve())
    client_key = str((CERTS_DIR / "client.key").resolve())

    pg_port: int = int(docker_services.port_for("db", 5432))
    redis_port: int = int(docker_services.port_for("redis", 6379))

    migrator_db_url = _build_pg_url(
        user="oltp_migrator",
        password=pg_migrator_pwd,
        host=docker_ip,
        port=pg_port,
        database=pg_db,
        ca_cert=ca_cert,
    )
    app_db_url = _build_pg_url(
        user="fastapi_app",
        password=pg_app_pwd,
        host=docker_ip,
        port=pg_port,
        database=pg_db,
        ca_cert=ca_cert,
    )
    auth_redis_url = _build_redis_url(
        user="cache_client",
        password=redis_cache_pwd,
        host=docker_ip,
        port=redis_port,
        db=0,
    )
    non_auth_redis_url = _build_redis_url(
        user="cache_client",
        password=redis_cache_pwd,
        host=docker_ip,
        port=redis_port,
        db=1,
    )
    rate_limit_redis_url = _build_redis_url(
        user="rate_limiter",
        password=redis_rl_pwd,
        host=docker_ip,
        port=redis_port,
        db=2,
    )
    admin_redis_urls = {
        db_idx: _build_redis_url(
            user="admin",
            password=redis_admin_pwd,
            host=docker_ip,
            port=redis_port,
            db=db_idx,
        )
        for db_idx in (0, 1, 2)
    }

    config = IntegrationConfig(
        docker_ip=docker_ip,
        pg_port=pg_port,
        redis_port=redis_port,
        app_db_url=app_db_url,
        migrator_db_url=migrator_db_url,
        auth_redis_url=auth_redis_url,
        non_auth_redis_url=non_auth_redis_url,
        rate_limit_redis_url=rate_limit_redis_url,
        admin_redis_urls=admin_redis_urls,
        ca_cert=ca_cert,
        client_cert=client_cert,
        client_key=client_key,
    )

    docker_services.wait_until_responsive(
        timeout=60.0,
        pause=0.5,
        check=lambda: _is_postgres_ready(
            user="oltp_migrator",
            password=pg_migrator_pwd,
            host=docker_ip,
            port=pg_port,
            database=pg_db,
            ca_cert=ca_cert,
        ),
    )
    docker_services.wait_until_responsive(
        timeout=30.0,
        pause=0.5,
        check=lambda: _is_redis_ready(admin_redis_urls[0], config.redis_tls_kwargs()),
    )

    original_settings = {
        "database_url": settings.database_url,
        "auth_redis_cache_url": settings.auth_redis_cache_url,
        "non_auth_redis_cache_url": settings.non_auth_redis_cache_url,
        "rate_limit_redis_cache_url": settings.rate_limit_redis_cache_url,
        "redis_ca_cert": settings.redis_ca_cert,
        "redis_client_cert": settings.redis_client_cert,
        "redis_client_key": settings.redis_client_key,
    }
    original_limiter = (
        limiter._storage_uri,
        limiter._storage_options,
        limiter._storage,
        limiter._limiter,
        limiter._storage_dead,
    )

    settings.database_url = config.app_db_url
    settings.auth_redis_cache_url = config.auth_redis_url
    settings.non_auth_redis_cache_url = config.non_auth_redis_url
    settings.rate_limit_redis_cache_url = config.rate_limit_redis_url
    settings.redis_ca_cert = config.ca_cert
    settings.redis_client_cert = config.client_cert
    settings.redis_client_key = config.client_key
    _rebind_rate_limiter(config.rate_limit_redis_url, config.redis_tls_kwargs())

    try:
        yield config
    finally:
        for attr_name, orig_value in original_settings.items():
            setattr(settings, attr_name, orig_value)
        (
            limiter._storage_uri,
            limiter._storage_options,
            limiter._storage,
            limiter._limiter,
            limiter._storage_dead,
        ) = original_limiter


@pytest.fixture(scope="session", autouse=True)
def migrated_and_seeded_db(integration_config: IntegrationConfig) -> None:
    """Apply Alembic migrations and populate seed data via ``DatabaseSeeder`` once per session.

    Args:
        integration_config: Active ephemeral Docker service configuration.
    """
    migration_env = {
        **os.environ,
        "MIGRATION_DATABASE_URL": integration_config.migrator_db_url,
        "PYTHONPATH": str(REPO_ROOT / "src"),
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=REPO_ROOT,
        env=migration_env,
        check=True,
    )

    seed_engine = sa.create_engine(integration_config.app_db_url, poolclass=sa.NullPool)
    try:
        with seed_engine.begin() as sync_conn:
            DatabaseSeeder(connection=sync_conn, data_dir=DATA_DIR).seed_db()
    finally:
        seed_engine.dispose()


@pytest.fixture(scope="session")
def sync_db_engine(
    integration_config: IntegrationConfig,
    migrated_and_seeded_db: None,
) -> Iterator[sa.Engine]:
    """Provide a synchronous SQLAlchemy engine for direct PostgreSQL assertions and cleanup.

    Args:
        integration_config: Active ephemeral Docker service configuration.
        migrated_and_seeded_db: Session fixture guaranteeing schema and seed data exist.

    Yields:
        sa.Engine: Synchronous SQLAlchemy engine connected to the test database.
    """
    _ = migrated_and_seeded_db
    engine = sa.create_engine(integration_config.app_db_url, poolclass=sa.NullPool)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
async def admin_redis_clients(
    integration_config: IntegrationConfig,
) -> AsyncIterator[dict[int, AsyncRedis]]:
    """Provide mTLS async Redis clients authenticated as ``admin`` for DBs 0, 1, and 2.

    Args:
        integration_config: Active ephemeral Docker service configuration.

    Yields:
        dict[int, AsyncRedis]: Mapping of Redis database index to async ``admin`` client.
    """
    tls_kwargs = integration_config.redis_tls_kwargs()
    clients: dict[int, AsyncRedis] = {
        db_idx: AsyncRedis.from_url(
            url,
            decode_responses=False,
            socket_connect_timeout=5,
            socket_timeout=5,
            **tls_kwargs,
        )
        for db_idx, url in integration_config.admin_redis_urls.items()
    }
    try:
        yield clients
    finally:
        for client in clients.values():
            await client.aclose()


@pytest.fixture(autouse=True)
async def flush_redis_dbs(admin_redis_clients: dict[int, AsyncRedis]) -> AsyncIterator[None]:
    """Ensure all three Redis databases start and end empty for every integration test.

    Args:
        admin_redis_clients: Admin Redis clients for DBs 0, 1, and 2.

    Yields:
        None: Control to the test with clean Redis databases.
    """
    for client in admin_redis_clients.values():
        await client.flushdb()
    try:
        yield
    finally:
        for client in admin_redis_clients.values():
            await client.flushdb()


@pytest.fixture
async def app_client(
    integration_config: IntegrationConfig,
    migrated_and_seeded_db: None,
) -> AsyncIterator[httpx.AsyncClient]:
    """Run FastAPI in-process inside its real lifespan and yield an ``httpx.AsyncClient``.

    Args:
        integration_config: Active ephemeral Docker service configuration.
        migrated_and_seeded_db: Session fixture guaranteeing schema and seed data exist.

    Yields:
        httpx.AsyncClient: Async HTTP client bound to the live ASGI application.
    """
    _ = (integration_config, migrated_and_seeded_db)
    async with lifespan(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            yield client


@pytest.fixture(scope="session")
def seeded_active_user() -> tuple[str, str]:
    """Provide credentials for a seeded active user from ``data/users.csv``.

    Returns:
        tuple[str, str]: ``(username, password)`` for an active test account.
    """
    return SEEDED_ACTIVE_USER


@pytest.fixture(scope="session")
def seeded_inactive_user() -> tuple[str, str]:
    """Provide credentials for a seeded inactive user from ``data/users.csv``.

    Returns:
        tuple[str, str]: ``(username, password)`` for an inactive test account.
    """
    return SEEDED_INACTIVE_USER


@pytest.fixture
async def auth_headers(
    app_client: httpx.AsyncClient,
    seeded_active_user: tuple[str, str],
) -> dict[str, str]:
    """Log in as a seeded active user and return Bearer authorization headers.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        seeded_active_user: Active user ``(username, password)`` pair.

    Returns:
        dict[str, str]: HTTP authorization header mapping with a valid Bearer JWT.
    """
    username, password = seeded_active_user
    response = await app_client.post(
        "/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert response.status_code == 200, f"Login failed: {response.text}"
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
