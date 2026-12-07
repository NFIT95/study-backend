"""Module to populate postgresql db with dummy data - this is an ad hoc module not consistent with best practices!"""

import asyncio
import csv
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from pwdlib import PasswordHash
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from study_backend.database.configs import CSVS_LOAD_ORDER, DATA_TYPE_CONVERTERS
from study_backend.database.engine import DbEngine

logger = logging.getLogger(__name__)


class DatabaseSeeder:  # pylint: disable=too-few-public-methods
    """Idempotently loads CSV seed files into PostgreSQL in FK-safe order."""

    def __init__(  # pylint: disable=dangerous-default-value, too-many-positional-arguments
        self,
        connection: Connection,
        data_dir: Path,
        schema: str = "oltp",
        csvs_load_order: tuple[tuple[str, str, tuple[str, ...]], ...] = CSVS_LOAD_ORDER,
        data_type_converters: dict[type, Callable[[str], Any]] = DATA_TYPE_CONVERTERS,
    ) -> None:
        """Initialize the database seeder.

        Args:
            connection: Synchronous SQLAlchemy database connection.
            data_dir: Path to the directory containing CSV seed files.
            schema: Target PostgreSQL schema name. Defaults to "oltp".
            csvs_load_order: Ordered tuple of (table_name, csv_filename, conflict_column)
                entries defining foreign-key-safe load order.
            data_type_converters: Mapping of Python types to callables used to coerce
                raw CSV string values.
        """
        self.connection = connection
        self.data_dir = data_dir
        self.schema = schema
        self.password_hash = PasswordHash.recommended()
        self.csvs_load_order = csvs_load_order
        self.data_type_converters = data_type_converters

    def _reflect_metadata(self) -> sa.MetaData:
        """Reflect all table definitions directly from the target PostgreSQL schema.

        Returns:
            A populated SQLAlchemy MetaData object containing the reflected tables.
        """
        reflected = sa.MetaData()
        reflected.reflect(bind=self.connection, schema=self.schema)
        return reflected

    def _read_csv(self, csv_path: Path) -> list[dict[str, str]]:
        """Read all rows from a CSV file as raw string dictionaries.

        Args:
            csv_path: Path to the CSV file to read.

        Returns:
            A list of dictionaries mapping column headers to raw string values.
        """
        with csv_path.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _transform_rows(
        self,
        table: sa.Table,
        table_name: str,
        raw_rows: list[dict[str, str]],
    ) -> list[dict[str, Any]]:
        """Hash user passwords and coerce CSV string values to SQLAlchemy column types.

        Args:
            table: Reflected SQLAlchemy Table object for the target table.
            table_name: Unqualified name of the target table.
            raw_rows: Raw row dictionaries read from the CSV file.

        Returns:
            A list of row dictionaries with values converted to their target Python types.
        """
        prepared_rows: list[dict[str, Any]] = []

        for raw in raw_rows:
            row: dict[str, Any] = dict(raw)

            if table_name == "users" and "password" in row:
                row["hashed_password"] = self.password_hash.hash(row.pop("password"))

            typed_row: dict[str, Any] = {}
            for col_name, value in row.items():
                cleaned = value.strip()
                if cleaned == "":
                    typed_row[col_name] = None
                    continue

                converter = self.data_type_converters.get(table.c[col_name].type.python_type)
                typed_row[col_name] = converter(cleaned) if converter else cleaned

            prepared_rows.append(typed_row)

        return prepared_rows

    def _insert_rows(
        self,
        table: sa.Table,
        rows: list[dict[str, Any]],
        conflict_cols: tuple[str, ...],
    ) -> None:
        """Insert rows idempotently using PostgreSQL ON CONFLICT DO NOTHING.

        Args:
            table: Reflected SQLAlchemy Table object to insert into.
            rows: Prepared row dictionaries ready for insertion.
            conflict_cols: Column names forming the unique or primary-key constraint.
        """
        stmt = (
            pg_insert(table).values(rows).on_conflict_do_nothing(index_elements=list(conflict_cols))
        )
        self.connection.execute(stmt)

    def _sync_sequence(self, table_name: str) -> None:
        """Advance PostgreSQL's primary-key sequence past the highest seeded ID.

        Args:
            table_name: Unqualified name of the table whose ID sequence should be synced.
        """
        fq_table = f"{self.schema}.{table_name}"
        self.connection.execute(
            sa.text(
                f"""
                SELECT setval(
                    pg_get_serial_sequence(:table_name, 'id'),
                    COALESCE((SELECT MAX(id) FROM {fq_table}), 1),
                    (SELECT MAX(id) IS NOT NULL FROM {fq_table})
                )
                """
            ),
            {"table_name": fq_table},
        )

    def seed_db(self) -> None:
        """Orchestrate reflecting, loading, transforming, inserting, and syncing all CSVs.

        Reflects the target PostgreSQL schema once, then iterates through the configured
        CSV load order to read, transform, and idempotently insert rows while syncing
        primary-key sequences for tables with explicit IDs.
        """
        db_metadata = self._reflect_metadata()

        for table_name, filename, conflict_col in self.csvs_load_order:
            csv_path = self.data_dir / filename
            if not csv_path.exists():
                continue

            raw_rows = self._read_csv(csv_path)
            if not raw_rows:
                continue

            table = db_metadata.tables[f"{self.schema}.{table_name}"]
            rows = self._transform_rows(table, table_name, raw_rows)
            self._insert_rows(table, rows, conflict_col)

            if "id" in raw_rows[0]:
                self._sync_sequence(table_name)


async def main() -> None:
    """Run the database seeder as an async CLI or container startup entrypoint.

    Initializes the shared async database engine via DbEngine, runs the synchronous
    DatabaseSeeder inside a transaction via `run_sync`, and guarantees engine
    disposal on exit.
    """
    data_dir = Path(__file__).resolve().parents[3] / "data"
    db_engine = DbEngine()
    db_engine.initialize_db_async_engine()

    if db_engine.async_db_engine is None:
        error_msg: str = "Async database engine failed to initialize."
        raise RuntimeError(error_msg)

    try:
        async with db_engine.async_db_engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: DatabaseSeeder(
                    connection=sync_conn,
                    data_dir=data_dir,
                ).seed_db()
            )
    finally:
        await db_engine.shut_db_async_engine_down()


if __name__ == "__main__":
    asyncio.run(main())
