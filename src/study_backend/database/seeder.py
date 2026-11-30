"""Module to populate postgresql db with dummy data - this is an ad hoc module not consistent with best practices!"""

import asyncio
import csv
from collections.abc import Callable
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from pwdlib import PasswordHash
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from study_backend.configs import metadata, settings
from study_backend.database.configs import CSVS_LOAD_ORDER, DATA_TYPE_CONVERTERS


class DatabaseSeeder:  # pylint: disable=too-few-public-methods
    """Idempotently loads CSV seed files into PostgreSQL in FK-safe order."""

    def __init__(  # pylint: disable=too-many-positional-arguments, dangerous-default-value
        self,
        connection: Connection,
        db_seeding_metadata: sa.MetaData,
        data_dir: Path,
        schema: str = "oltp",
        csvs_load_order: tuple[tuple[str, str, str], ...] = CSVS_LOAD_ORDER,
        data_type_converters: dict[type, Callable[[str], Any]] = DATA_TYPE_CONVERTERS,
    ) -> None:
        self.connection = connection
        self.metadata = db_seeding_metadata
        self.data_dir = data_dir
        self.schema = schema
        self.password_hash = PasswordHash.recommended()
        self.csvs_load_order = csvs_load_order
        self.data_type_converters = data_type_converters

    def _read_csv(self, csv_path: Path) -> list[dict[str, str]]:
        """Read all rows from a CSV file as raw string dictionaries."""
        with csv_path.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _transform_rows(
        self,
        table: sa.Table,
        table_name: str,
        raw_rows: list[dict[str, str]],
    ) -> list[dict[str, Any]]:
        """Hash user passwords and coerce CSV string values to SQLAlchemy column types."""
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
        conflict_col: str,
    ) -> None:
        """Insert rows idempotently using PostgreSQL ON CONFLICT DO NOTHING."""
        stmt = pg_insert(table).values(rows).on_conflict_do_nothing(index_elements=[conflict_col])
        self.connection.execute(stmt)

    def _sync_sequence(self, table_name: str) -> None:
        """Advance PostgreSQL's primary-key sequence past the highest seeded ID."""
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
        """Orchestrate loading, transforming, inserting, and syncing all seed CSVs."""
        for table_name, filename, conflict_col in self.csvs_load_order:
            csv_path = self.data_dir / filename
            if not csv_path.exists():
                continue

            raw_rows = self._read_csv(csv_path)
            if not raw_rows:
                continue

            table = self.metadata.tables[f"{self.schema}.{table_name}"]
            rows = self._transform_rows(table, table_name, raw_rows)
            self._insert_rows(table, rows, conflict_col)

            if "id" in raw_rows[0]:
                self._sync_sequence(table_name)


async def main() -> None:
    data_dir = Path(__file__).resolve().parents[3] / "data"
    engine = create_async_engine(str(settings.database_url))

    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: DatabaseSeeder(
                connection=sync_conn,
                db_seeding_metadata=metadata,
                data_dir=data_dir,
            ).seed_db()
        )

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
