"""Module to store integration test fixtures backed by Docker Compose PostgreSQL and mTLS Redis."""

import importlib
import os
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import httpx
import psycopg
import pytest
import redis
import redis.asyncio as aioredis
from alembic.config import Config as AlembicConfig
from dotenv import load_dotenv
from sqlalchemy import MetaData, text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from alembic import command as alembic_command
from study_backend.main import app
from tests.integration.seed import seed_user

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CERTS_DIR = PROJECT_ROOT / "certs"
CA_CERT = CERTS_DIR / "ca.crt"
CLIENT_CERT = CERTS_DIR / "client.crt"
CLIENT_KEY = CERTS_DIR / "client.key"

# Populate os.environ from .env so pytest sees the same passwords as Docker Compose.
load_dotenv(PROJECT_ROOT / ".env", override=False)


@dataclass(frozen=True)
class PostgresUrls:
    """Connection URLs for the ephemeral test PostgreSQL container."""

    host: str
    port: int
    db_name: str
    app_url: str
    migration_url: str
    admin_url: str


@dataclass(frozen=True)
class RedisUrls:
    """Connection URLs and coordinates for the ephemeral mTLS Redis container."""

    host: str
    port: int
    auth_url: str
    non_auth_url: str
    rate_limit_url: str
    cache_password: str
    rate_limit_password: str
    admin_password: str


def _require_env(var_name: str) -> str:
    """Reads a required environment variable or fails fast with a clear message.

    Args:
        var_name: Name of the environment variable to read.

    Returns:
        str: The non-empty environment variable value.

    Raises:
        RuntimeError: If the variable is unset or empty.
    """
    value = os.getenv(var_name)
    if not value:
        error_msg: str = (
            f"Missing required environment variable '{var_name}' for integration tests. "
            "Ensure .env is present!"
        )
        raise RuntimeError(error_msg)
    return value


def _build_pg_url(
    user: str,
    password: str,
    host: str,
    port: int,
    db_name: str,
    sqlalchemy_driver: bool = True,
) -> str:
    """Builds a TLS-enabled PostgreSQL connection URL pointing at the host port.

    Uses ``sslmode=verify-ca`` against ``./certs/ca.crt`` so connections to
    ``127.0.0.1`` validate the CA chain even if ``postgres.crt`` only lists
    the Docker service name ``db`` in its SAN.

    Args:
        user: PostgreSQL role name.
        password: Role password.
        host: Host IP mapped by Docker.
        port: Ephemeral host port mapped to container port 5432.
        db_name: Target database name.
        sqlalchemy_driver: When True, prefixes ``postgresql+psycopg://``;
            otherwise uses plain ``postgresql://`` for direct ``psycopg`` calls.

    Returns:
        str: Formatted PostgreSQL connection URI.
    """
    scheme = "postgresql+psycopg" if sqlalchemy_driver else "postgresql"
    encoded_pw = quote_plus(password)
    encoded_ca = quote_plus(str(CA_CERT))
    postgres_url: str = (
        f"{scheme}://{user}:{encoded_pw}@{host}:{port}/{db_name}"
        f"?sslmode=verify-ca&sslrootcert={encoded_ca}"
    )
    return postgres_url


def _redis_ssl_kwargs() -> dict[str, Any]:
    """Returns shared mTLS keyword arguments for ``redis`` / ``redis.asyncio`` clients.

    Returns:
        dict[str, Any]: TLS configuration validated against the local CA and
        client certificate without hostname mismatch errors on ``127.0.0.1``.
    """
    return {
        "ssl": True,
        "ssl_ca_certs": str(CA_CERT),
        "ssl_certfile": str(CLIENT_CERT),
        "ssl_keyfile": str(CLIENT_KEY),
        "ssl_check_hostname": False,
    }


def _is_base_settings_instance(obj: Any) -> bool:
    """Checks whether an object is a Pydantic ``BaseSettings`` instance."""
    return not isinstance(obj, type) and any(
        cls.__name__ == "BaseSettings" for cls in type(obj).__mro__
    )


def _refresh_study_backend_settings() -> list[tuple[Any, dict[str, Any]]]:
    """Reloads cached ``study_backend.settings`` objects from current ``os.environ``.

    Returns:
        list[tuple[Any, dict[str, Any]]]: Snapshots of original singleton field
        values to restore during teardown.
    """
    snapshots: list[tuple[Any, dict[str, Any]]] = []
    settings_mod = importlib.import_module("study_backend.settings")

    get_settings = getattr(settings_mod, "get_settings", None)
    if callable(get_settings) and hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()

    seen_ids: set[int] = set()
    for obj in vars(settings_mod).values():
        if not _is_base_settings_instance(obj) or id(obj) in seen_ids:
            continue
        seen_ids.add(id(obj))
        model_fields = getattr(type(obj), "model_fields", None)
        if not model_fields:
            continue
        fresh = type(obj)()
        old_values = {name: getattr(obj, name) for name in model_fields}
        snapshots.append((obj, old_values))
        for name in model_fields:
            object.__setattr__(obj, name, getattr(fresh, name))

    return snapshots


def _restore_study_backend_settings(snapshots: list[tuple[Any, dict[str, Any]]]) -> None:
    """Restores original ``study_backend.settings`` singleton fields and clears caches.

    Args:
        snapshots: Original field snapshots captured by ``_refresh_study_backend_settings``.
    """
    for obj, old_values in snapshots:
        for name, old_val in old_values.items():
            object.__setattr__(obj, name, old_val)

    settings_mod = importlib.import_module("study_backend.settings")
    get_settings = getattr(settings_mod, "get_settings", None)
    if callable(get_settings) and hasattr(get_settings, "cache_clear"):
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# pytest-docker hooks
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def docker_compose_file() -> list[str]:
    """Points ``pytest-docker`` at the base Compose file plus the test override.

    Returns:
        list[str]: Ordered paths passed to ``docker compose -f ...``.
    """
    return [
        str(PROJECT_ROOT / "docker-compose.yml"),
        str(PROJECT_ROOT / "docker-compose.test.yml"),
    ]


@pytest.fixture(scope="session")
def docker_compose_project_name(worker_id: str) -> str:
    """Isolates each xdist worker's Compose stack from other workers and local dev.

    Args:
        worker_id: Worker identifier provided by ``pytest-xdist`` (or ``"master"``
            when running without parallel workers).

    Returns:
        str: Worker-scoped Docker Compose project name.
    """
    return f"study_backend_integration_{worker_id}"


# ---------------------------------------------------------------------------
# Session-scoped service readiness & schema migrations
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def postgres_urls(docker_ip: str, docker_services: Any) -> PostgresUrls:
    """Waits until the test PostgreSQL container accepts TLS connections and roles exist.

    Args:
        docker_ip: Host IP provided by ``pytest-docker``.
        docker_services: Service manager provided by ``pytest-docker``.

    Returns:
        PostgresUrls: App, migrator, and admin URLs for the running container.
    """
    port = docker_services.port_for("db", 5432)
    db_name = _require_env("POSTGRES_DB")
    admin_user = _require_env("POSTGRES_USER")
    admin_pw = _require_env("POSTGRES_PASSWORD")
    migrator_pw = _require_env("POSTGRES_MIGRATOR_PASSWORD")
    app_pw = _require_env("POSTGRES_APP_PASSWORD")
    last_error: Exception | None = None

    migrator_psycopg_url = _build_pg_url(
        user="oltp_migrator",
        password=migrator_pw,
        host=docker_ip,
        port=port,
        db_name=db_name,
        sqlalchemy_driver=False,
    )

    def _is_ready() -> bool:
        nonlocal last_error
        try:
            with psycopg.connect(migrator_psycopg_url, connect_timeout=2) as conn:
                conn.execute("SELECT 1")
            return True
        except psycopg.Error as exc:
            last_error = exc
            return False

    try:
        docker_services.wait_until_responsive(timeout=60.0, pause=0.5, check=_is_ready)
    except Exception as exc:
        error_msg: str = (
            f"PostgreSQL readiness timed out on {docker_ip}:{port}; last error: {last_error!r}"
        )
        raise RuntimeError(error_msg) from exc

    return PostgresUrls(
        host=docker_ip,
        port=port,
        db_name=db_name,
        app_url=_build_pg_url(
            user="fastapi_app",
            password=app_pw,
            host=docker_ip,
            port=port,
            db_name=db_name,
        ),
        migration_url=_build_pg_url(
            user="oltp_migrator",
            password=migrator_pw,
            host=docker_ip,
            port=port,
            db_name=db_name,
        ),
        admin_url=_build_pg_url(
            user=admin_user,
            password=admin_pw,
            host=docker_ip,
            port=port,
            db_name=db_name,
        ),
    )


@pytest.fixture(scope="session")
def redis_urls(docker_ip: str, docker_services: Any) -> RedisUrls:
    """Waits until the test mTLS Redis container responds to authenticated ``PING``.

    Args:
        docker_ip: Host IP provided by ``pytest-docker``.
        docker_services: Service manager provided by ``pytest-docker``.

    Returns:
        RedisUrls: Connection URLs for DB 0 (auth), DB 1 (non-auth), and DB 2 (rate limit).
    """
    port = docker_services.port_for("redis", 6379)
    cache_pw = _require_env("REDIS_CACHE_PASSWORD")
    rate_limit_pw = _require_env("REDIS_RATE_LIMIT_PASSWORD")
    admin_pw = _require_env("REDIS_ADMIN_PASSWORD")
    last_error: Exception | None = None

    def _is_ready() -> bool:
        nonlocal last_error
        client = redis.Redis(
            host=docker_ip,
            port=port,
            db=0,
            username="cache_client",
            password=cache_pw,
            socket_connect_timeout=2,
            **_redis_ssl_kwargs(),
        )
        try:
            return bool(client.ping())
        except redis.RedisError as exc:
            last_error = exc
            return False
        finally:
            client.close()

    try:
        docker_services.wait_until_responsive(timeout=30.0, pause=0.5, check=_is_ready)
    except Exception as exc:
        error_msg: str = (
            f"Redis readiness timed out on {docker_ip}:{port}; last error: {last_error!r}"
        )
        raise RuntimeError(error_msg) from exc

    enc_cache_pw = quote_plus(cache_pw)
    enc_rl_pw = quote_plus(rate_limit_pw)
    return RedisUrls(
        host=docker_ip,
        port=port,
        auth_url=f"rediss://cache_client:{enc_cache_pw}@{docker_ip}:{port}/0",
        non_auth_url=f"rediss://cache_client:{enc_cache_pw}@{docker_ip}:{port}/1",
        rate_limit_url=f"rediss://rate_limiter:{enc_rl_pw}@{docker_ip}:{port}/2",
        cache_password=cache_pw,
        rate_limit_password=rate_limit_pw,
        admin_password=admin_pw,
    )


@pytest.fixture(scope="session")
def apply_migrations(postgres_urls: PostgresUrls) -> None:
    """Runs ``alembic upgrade head`` once against the ephemeral test database.

    Args:
        postgres_urls: Connection details for the live test PostgreSQL container.
    """
    previous_url = os.environ.get("MIGRATION_DATABASE_URL")
    os.environ["MIGRATION_DATABASE_URL"] = postgres_urls.migration_url
    try:
        alembic_cfg = AlembicConfig(toml_file=PROJECT_ROOT / "pyproject.toml")
        alembic_cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
        alembic_cfg.set_main_option(
            "sqlalchemy.url",
            postgres_urls.migration_url.replace("%", "%%"),
        )
        alembic_command.upgrade(alembic_cfg, "head")
    finally:
        if previous_url is None:
            os.environ.pop("MIGRATION_DATABASE_URL", None)
        else:
            os.environ["MIGRATION_DATABASE_URL"] = previous_url


@pytest.fixture(scope="session")
def integration_app_env(
    postgres_urls: PostgresUrls,
    redis_urls: RedisUrls,
    apply_migrations: None,  # noqa: ARG001
) -> Iterator[None]:
    """Exports test PostgreSQL, mTLS Redis, and cert paths into ``os.environ`` and settings.

    Args:
        postgres_urls: Live test PostgreSQL URLs.
        redis_urls: Live test Redis URLs.
        apply_migrations: Ensures schema migrations complete before app startup.

    Yields:
        None: Active for the duration of the integration test session.
    """
    overrides = {
        "DATABASE_URL": postgres_urls.app_url,
        "AUTH_REDIS_CACHE_URL": redis_urls.auth_url,
        "NON_AUTH_REDIS_CACHE_URL": redis_urls.non_auth_url,
        "RATE_LIMIT_REDIS_CACHE_URL": redis_urls.rate_limit_url,
        "REDIS_CA_CERT": str(CA_CERT),
        "REDIS_CLIENT_CERT": str(CLIENT_CERT),
        "REDIS_CLIENT_KEY": str(CLIENT_KEY),
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    snapshots = _refresh_study_backend_settings()
    try:
        yield
    finally:
        for key, old_val in previous.items():
            if old_val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old_val
        _restore_study_backend_settings(snapshots)


# ---------------------------------------------------------------------------
# Per-test isolation & cleanup
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
async def clean_postgres(
    postgres_urls: PostgresUrls,
    apply_migrations: None,  # noqa: ARG001
) -> AsyncIterator[None]:
    """Truncates all ``oltp`` tables after each test while preserving schema and migrations.

    Args:
        postgres_urls: Live test PostgreSQL URLs.
        apply_migrations: Ensures ``oltp`` tables exist before tests run.

    Yields:
        None: Runs cleanup after each test completes.
    """
    yield

    engine = create_async_engine(postgres_urls.admin_url)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables "
                    "WHERE schemaname = 'oltp' AND tablename != 'alembic_version'"
                )
            )
            tables = [f'oltp."{row[0]}"' for row in result.fetchall()]
            if tables:
                await conn.execute(
                    text(f"TRUNCATE TABLE {', '.join(tables)} RESTART IDENTITY CASCADE")
                )
    finally:
        await engine.dispose()


@pytest.fixture(autouse=True)
async def clean_redis(redis_urls: RedisUrls) -> AsyncIterator[None]:
    """Flushes Redis DBs 0, 1, and 2 after each test using the ``admin`` ACL account."""
    yield

    for db_index in (0, 1, 2):
        client = aioredis.Redis(
            host=redis_urls.host,
            port=redis_urls.port,
            db=db_index,
            username="admin",
            password=redis_urls.admin_password,
            **_redis_ssl_kwargs(),
        )
        try:
            await client.flushdb()
        finally:
            await client.aclose()


@pytest.fixture
async def admin_redis_client(redis_urls: RedisUrls) -> AsyncIterator[aioredis.Redis]:
    """Provides an ``admin`` mTLS Redis client for cross-DB key inspection in tests."""
    client = aioredis.Redis(
        host=redis_urls.host,
        port=redis_urls.port,
        db=0,
        username="admin",
        password=redis_urls.admin_password,
        **_redis_ssl_kwargs(),
    )
    try:
        yield client
    finally:
        await client.aclose()


# ---------------------------------------------------------------------------
# Per-test DB, Redis, and FastAPI AsyncClient fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
async def db_engine(
    postgres_urls: PostgresUrls,
    apply_migrations: None,  # noqa: ARG001
) -> AsyncIterator[AsyncEngine]:
    """Provides a function-scoped SQLAlchemy ``AsyncEngine`` for seeding and assertions.

    Args:
        postgres_urls: Live test PostgreSQL URLs.
        apply_migrations: Ensures schema migrations are applied first.

    Yields:
        AsyncEngine: Engine connected as ``fastapi_app`` to the test database.
    """
    engine = create_async_engine(postgres_urls.app_url)
    try:
        yield engine
    finally:
        await engine.dispose()


@pytest.fixture
async def db_connection(db_engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """Provides an active ``AsyncConnection`` for direct DB seeding and verification.

    Args:
        db_engine: Function-scoped SQLAlchemy ``AsyncEngine``.

    Yields:
        AsyncConnection: Open database connection.
    """
    async with db_engine.connect() as conn:
        yield conn


@pytest.fixture
async def auth_redis_client(redis_urls: RedisUrls) -> AsyncIterator[aioredis.Redis]:
    """Provides an async mTLS Redis client bound to DB 0 (auth cache).

    Args:
        redis_urls: Live test Redis coordinates and ACL credentials.

    Yields:
        aioredis.Redis: Connected Redis client for DB 0.
    """
    client = aioredis.Redis(
        host=redis_urls.host,
        port=redis_urls.port,
        db=0,
        username="cache_client",
        password=redis_urls.cache_password,
        **_redis_ssl_kwargs(),
    )
    try:
        yield client
    finally:
        await client.aclose()


@pytest.fixture
async def non_auth_redis_client(redis_urls: RedisUrls) -> AsyncIterator[aioredis.Redis]:
    """Provides an async mTLS Redis client bound to DB 1 (non-auth query cache).

    Args:
        redis_urls: Live test Redis coordinates and ACL credentials.

    Yields:
        aioredis.Redis: Connected Redis client for DB 1.
    """
    client = aioredis.Redis(
        host=redis_urls.host,
        port=redis_urls.port,
        db=1,
        username="cache_client",
        password=redis_urls.cache_password,
        **_redis_ssl_kwargs(),
    )
    try:
        yield client
    finally:
        await client.aclose()


@pytest.fixture
async def async_client(
    integration_app_env: None,  # noqa: ARG001
) -> AsyncIterator[httpx.AsyncClient]:
    """Provides an ``httpx.AsyncClient`` driving the FastAPI app with full lifespan.

    Args:
        integration_app_env: Ensures test env vars and migrations are ready.

    Yields:
        httpx.AsyncClient: Async HTTP client mounted against the live ASGI app.
    """
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
        ) as client:
            yield client


@pytest.fixture
async def reflected_oltp_metadata(db_connection: AsyncConnection) -> MetaData:
    """Reflects the live migrated ``oltp`` schema into an isolated ``MetaData`` registry.

    Args:
        db_connection: Active connection to the migrated test database.

    Returns:
        MetaData: ``MetaData`` populated with all tables in schema ``oltp``.
    """
    md = MetaData()
    await db_connection.run_sync(md.reflect, schema="oltp")
    return md


@pytest.fixture
async def auth_headers(
    async_client: httpx.AsyncClient,
    db_connection: AsyncConnection,
) -> dict[str, str]:
    """Seeds an active user, logs in, and returns a Bearer ``Authorization`` header dict.

    Args:
        async_client: Live ASGI HTTP client.
        db_connection: Active connection to the test PostgreSQL database.

    Returns:
        dict[str, str]: Header dictionary containing a valid Bearer token.
    """
    await seed_user(
        db_connection,
        username="integration_tester",
        password="StrongPassword123!",
        is_active=True,
    )
    login_resp = await async_client.post(
        "/v1/auth/login",
        data={"username": "integration_tester", "password": "StrongPassword123!"},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
