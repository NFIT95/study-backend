"""Module to store integration tests verifying Alembic migrations match SQLAlchemy metadata."""

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.script import ScriptDirectory

from study_backend.database.registry import metadata

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[2]
PARTITION_PREFIXES = ("trades_", "shipments_", "deliveries_")


def test_alembic_version_is_at_head(sync_db_engine: sa.Engine) -> None:
    """Verify PostgreSQL's ``oltp.alembic_version`` matches the repository migration head.

    Args:
        sync_db_engine: Synchronous SQLAlchemy engine bound to the test database.
    """
    alembic_cfg = Config(toml_file=str(REPO_ROOT / "pyproject.toml"))
    alembic_cfg.set_main_option("script_location", str(REPO_ROOT / "alembic"))
    expected_head = ScriptDirectory.from_config(alembic_cfg).get_current_head()

    with sync_db_engine.connect() as conn:
        current_revision = conn.execute(
            sa.text("SELECT version_num FROM oltp.alembic_version")
        ).scalar_one()

    assert expected_head is not None
    assert current_revision == expected_head


def test_reflected_schema_matches_sqlalchemy_metadata(sync_db_engine: sa.Engine) -> None:
    """Verify migrated tables, columns, primary keys, and nullability match ``metadata``.

    Args:
        sync_db_engine: Synchronous SQLAlchemy engine bound to the test database.
    """
    reflected = sa.MetaData()
    with sync_db_engine.connect() as conn:
        reflected.reflect(bind=conn, schema="oltp")

    reflected_logical_tables = {
        full_name
        for full_name, table in reflected.tables.items()
        if table.name != "alembic_version" and not table.name.startswith(PARTITION_PREFIXES)
    }
    expected_tables = set(metadata.tables.keys())
    assert reflected_logical_tables == expected_tables

    for full_name, model_table in metadata.tables.items():
        db_table = reflected.tables[full_name]

        assert {col.name for col in db_table.columns} == {col.name for col in model_table.columns}
        assert {col.name for col in db_table.primary_key.columns} == {
            col.name for col in model_table.primary_key.columns
        }
        for model_col in model_table.columns:
            db_col = db_table.c[model_col.name]
            assert db_col.nullable == model_col.nullable, (
                f"Nullability mismatch on {full_name}.{model_col.name}"
            )


def test_partitions_and_seeded_rows_exist(sync_db_engine: sa.Engine) -> None:
    """Verify child partitions and initial seeded data are present after session setup.

    Args:
        sync_db_engine: Synchronous SQLAlchemy engine bound to the test database.
    """
    inspector = sa.inspect(sync_db_engine)
    oltp_table_names = set(inspector.get_table_names(schema="oltp"))

    for prefix in PARTITION_PREFIXES:
        matching_partitions = [name for name in oltp_table_names if name.startswith(prefix)]
        assert matching_partitions, f"Expected child partitions starting with '{prefix}'"

    with sync_db_engine.connect() as conn:
        for table_name in ("users", "commodities", "units_of_measure", "products", "trades"):
            row_count = conn.execute(
                sa.text(f"SELECT COUNT(*) FROM oltp.{table_name}")
            ).scalar_one()
            assert row_count > 0, f"Expected seeded rows in oltp.{table_name}"
