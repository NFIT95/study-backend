import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import asyncio
import logging
from typing import Any

from sqlalchemy import pool
from sqlalchemy.ext.asyncio import async_engine_from_config
from sqlalchemy.schema import CreateSchema

import study_backend.database.auth_models.users
import study_backend.database.models.logistics
import study_backend.database.models.parties
import study_backend.database.models.products
import study_backend.database.models.transactions
from alembic import context
from study_backend.database.registry import metadata
from study_backend.settings import settings

logging.basicConfig(level=logging.INFO, format="%(levelname)-5.5s [%(name)s] %(message)s")

PARTITION_PREFIXES = ("trades_", "shipments_", "deliveries_")

migration_url: str = os.environ["MIGRATION_DATABASE_URL"]
context.config.set_main_option("sqlalchemy.url", migration_url.replace("%", "%%"))


def include_object(
    _object: Any,
    name: str | None,
    type_: str,
    reflected: bool,
    _compare_to: Any,
) -> bool:
    """Ignore reflected child partitions so autogenerate never drops them."""
    if type_ == "table" and reflected and name and name.startswith(PARTITION_PREFIXES):
        return False
    return True


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = str(settings.database_url)
    context.configure(
        url=url,
        target_metadata=metadata,
        literal_binds=True,
        include_schemas=True,
        dialect_opts={"paramstyle": "named"},
        include_object=include_object,
        version_table_schema="oltp",
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection) -> None:
    """Synchronous helper to run the migrations."""
    context.configure(
        connection=connection,
        target_metadata=metadata,
        include_schemas=True,
        include_object=include_object,
        version_table_schema="oltp",
    )

    schemas = {table.schema for table in metadata.tables.values() if table.schema}

    with context.begin_transaction():
        for schema in sorted(schemas):
            connection.execute(CreateSchema(schema, if_not_exists=True))
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.
    """
    configuration = context.config.get_section(context.config.config_ini_section) or {}
    configuration["sqlalchemy.url"] = str(settings.database_url)

    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
