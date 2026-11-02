"""Alembic environment configuration for async SQLAlchemy migrations."""

import asyncio
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic.config import Config
from sqlalchemy import MetaData, pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine, async_engine_from_config

from alembic import context

# 1. Dynamically append the 'src' directory to the Python path
# This allows Alembic to resolve 'study_backend' from the repository root.
src_path: str = str(Path(__file__).resolve().parent.parent / "src")
if src_path not in sys.path:
    sys.path.append(src_path)

import study_backend.database.auth_models  # noqa: F401
import study_backend.database.logistics_models  # noqa: F401

from study_backend.configs import metadata, settings

config: Config = context.config

if settings.database_url:
    config.set_main_option("sqlalchemy.url", settings.database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata: MetaData = metadata


def run_migrations_offline() -> None:
    """Runs migrations in 'offline' mode.

    This configures the context with just a URL and not an Engine, allowing
    Alembic to generate raw SQL scripts without establishing a live connection.
    """
    url: str | None = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        include_schemas=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Synchronous wrapper to execute Alembic's internal migration logic.

    Args:
        connection (Connection): The active SQLAlchemy database connection
            passed down from the async runtime bridge.
    """
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_schemas=True,
        version_table_schema="oltp",
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Establishes an async database connection and bridges to the sync runner.

    This function creates the AsyncEngine, connects to PostgreSQL via asyncpg,
    and passes the connection to SQLAlchemy's run_sync() utility.
    """
    connectable: AsyncEngine = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Runs migrations in 'online' mode.

    This acts as the synchronous entrypoint for the Alembic CLI, triggering
    the asynchronous event loop required by the database driver.
    """
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
