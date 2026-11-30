"""create_partitions

Revision ID: 01
Revises: b0a76a7c8b63
Create Date: 2026-11-30 08:07:23.063425+00:00

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "01"
down_revision: str | Sequence[str] | None = "b0a76a7c8b63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create initial range and default partitions for partitioned tables."""
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS oltp.trades_2026_q4
        PARTITION OF oltp.trades
        FOR VALUES FROM ('2026-10-01') TO ('2027-01-01');
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS oltp.trades_default
        PARTITION OF oltp.trades DEFAULT;
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS oltp.shipments_2026_q4
        PARTITION OF oltp.shipments
        FOR VALUES FROM ('2026-10-01') TO ('2027-01-01');
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS oltp.shipments_default
        PARTITION OF oltp.shipments DEFAULT;
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS oltp.deliveries_2026_q4
        PARTITION OF oltp.deliveries
        FOR VALUES FROM ('2026-10-01') TO ('2027-01-01');
        """
    )
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS oltp.deliveries_default
        PARTITION OF oltp.deliveries DEFAULT;
        """
    )


def downgrade() -> None:
    """Drop created partitions."""
    op.execute("DROP TABLE IF EXISTS oltp.deliveries_default;")
    op.execute("DROP TABLE IF EXISTS oltp.deliveries_2026_q4;")
    op.execute("DROP TABLE IF EXISTS oltp.shipments_default;")
    op.execute("DROP TABLE IF EXISTS oltp.shipments_2026_q4;")
    op.execute("DROP TABLE IF EXISTS oltp.trades_default;")
    op.execute("DROP TABLE IF EXISTS oltp.trades_2026_q4;")
