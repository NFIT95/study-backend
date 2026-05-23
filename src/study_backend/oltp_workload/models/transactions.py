"""Module to store database transactions models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Table,
    func,
)

from study_backend.models import metadata

trades_table = Table(
    "trades",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "product_id",
        Integer,
        ForeignKey("oltp.products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "counterparty_id",
        Integer,
        ForeignKey("oltp.counterparties.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "trade_date",
        Date,
        nullable=False,
        index=True,
    ),
    Column(
        "direction",
        String(10),
        nullable=False,
        index=True,
    ),  # 'Buy' or 'Sell'
    Column("quantity", Numeric(15, 4), nullable=False),
    Column("price_per_unit", Numeric(19, 6), nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    schema="oltp",
)

shipments_table = Table(
    "shipments",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "transport_asset_id",
        Integer,
        ForeignKey("oltp.transport_assets.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "carrier_id",
        Integer,
        ForeignKey("oltp.carriers.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "origin_location_id",
        Integer,
        ForeignKey("oltp.locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "destination_location_id",
        Integer,
        ForeignKey("oltp.locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "estimated_arrival",
        Date,
        nullable=False,
        index=True,
    ),
    Column(
        "actual_arrival",
        Date,
        nullable=False,
        index=True,
    ),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    schema="oltp",
)

deliveries_table = Table(
    "deliveries",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "trade_id",
        Integer,
        ForeignKey("oltp.trades.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "location_id",
        Integer,
        ForeignKey("oltp.locations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column(
        "shipment_id",
        Integer,
        ForeignKey("oltp.shipments.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    ),
    Column("delivered_quantity", Numeric(15, 4), nullable=False),
    Column(
        "delivery_date",
        Date,
        nullable=False,
        index=True,
    ),
    Column(
        "status",
        String(50),
        nullable=False,
        server_default="Pending",
        index=True,
    ),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    schema="oltp",
)
