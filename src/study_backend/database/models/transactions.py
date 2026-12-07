"""Module to store database transactions models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Integer,
    Numeric,
    String,
    Table,
)
from sqlalchemy.sql.functions import now

from study_backend.database.metadata import metadata

trades_table = Table(
    "trades",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the executed trade.",
    ),
    Column(
        "product_id",
        Integer,
        ForeignKey("oltp.products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key linking to the specific product being bought or sold.",
    ),
    Column(
        "counterparty_id",
        Integer,
        ForeignKey("oltp.counterparties.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key linking to the external trading partner on the other side of the transaction.",
    ),
    Column(
        "trade_date",
        Date,
        primary_key=True,  # required for partitioning in postgresql
        index=True,
        comment="The official execution date when the trade agreement was legally finalized.",
    ),
    Column(
        "direction",
        String(10),
        nullable=False,
        index=True,
        comment="The side of the transaction from the firm's perspective (typically 'Buy' or 'Sell').",
    ),
    Column(
        "quantity",
        Numeric(15, 4),
        nullable=False,
        comment="Total volume or mass of the product traded, measured in the product's default unit of measure.",
    ),
    Column(
        "price_per_unit",
        Numeric(19, 6),
        nullable=False,
        comment="Agreed financial price for a single unit of the product.",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=now(),
        nullable=False,
        comment="Timestamp of when the trade record was initially created in the system.",
    ),
    postgresql_partition_by="RANGE (trade_date)",
    schema="oltp",
)

shipments_table = Table(
    "shipments",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the physical shipment.",
    ),
    Column(
        "transport_asset_id",
        Integer,
        ForeignKey("oltp.transport_assets.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key linking to the specific physical asset executing the movement (e.g., the exact vessel, truck, or railcar).",
    ),
    Column(
        "carrier_id",
        Integer,
        ForeignKey("oltp.carriers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key linking to the logistics company responsible for operating the asset and managing the transport.",
    ),
    Column(
        "origin_location_id",
        Integer,
        ForeignKey("oltp.locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key linking to the physical facility or port where the commodity is loaded (point of origin).",
    ),
    Column(
        "destination_location_id",
        Integer,
        ForeignKey("oltp.locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key linking to the physical facility or port where the commodity is discharged (point of delivery).",
    ),
    Column(
        "estimated_arrival",
        Date,
        nullable=False,
        index=True,
        comment="Projected date when the shipment is expected to arrive at the destination location (ETA).",
    ),
    Column(
        "actual_arrival",
        Date,
        primary_key=True,  # required for partitioning in postgresql
        index=True,
        comment="Recorded date when the shipment physically arrived at its destination (ATA).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=now(),
        nullable=False,
        comment="Timestamp of when the shipment record was initially created in the system.",
    ),
    postgresql_partition_by="RANGE (actual_arrival)",
    schema="oltp",
)

deliveries_table = Table(
    "deliveries",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the delivery event.",
    ),
    Column(
        "trade_id",
        Integer,
        nullable=False,
        index=True,
        comment="Foreign key linking to the specific commercial trade contract this delivery is fulfilling.",
    ),
    Column(
        "location_id",
        Integer,
        ForeignKey("oltp.locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key linking to the physical facility or terminal where the commodity was discharged/delivered.",
    ),
    Column(
        "shipment_id",
        Integer,
        nullable=False,
        index=True,
        comment="Foreign key linking to the specific logistics movement (shipment) that physically executed this delivery.",
    ),
    Column(
        "delivered_quantity",
        Numeric(15, 4),
        nullable=False,
        comment="The actual measured volume or mass physically delivered, which may differ slightly from the original trade quantity due to operational variances or loss.",
    ),
    Column(
        "status",
        String(50),
        nullable=False,
        server_default="Pending",
        index=True,
        comment="Current lifecycle state of the delivery (e.g., Pending, In Transit, Discharging, Completed, Reconciled).",
    ),
    Column(
        "delivery_date",
        Date,
        primary_key=True,  # required for partitioning in postgresql
        index=True,
        comment="The official date the physical transfer of the commodity was completed and ownership typically transfers.",
    ),
    Column(
        "actual_arrival",
        Date,
        nullable=False,
        index=True,
        comment="Recorded date when the shipment physically arrived at its destination (ATA).",
    ),
    Column(
        "trade_date",
        Date,
        nullable=False,
        index=True,
        comment="The official execution date when the trade agreement was legally finalized.",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=now(),
        nullable=False,
        comment="Timestamp of when the delivery record was initially created in the system.",
    ),
    ForeignKeyConstraint(
        ["trade_id", "trade_date"],
        ["oltp.trades.id", "oltp.trades.trade_date"],
        ondelete="RESTRICT",
    ),
    ForeignKeyConstraint(
        ["shipment_id", "actual_arrival"],
        ["oltp.shipments.id", "oltp.shipments.actual_arrival"],
        ondelete="RESTRICT",
    ),
    postgresql_partition_by="RANGE (delivery_date)",
    schema="oltp",
)
