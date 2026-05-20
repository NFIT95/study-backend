"""Module to store database transactions models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Float,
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
    Column("product_id", Integer, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False),
    Column(
        "counterparty_id",
        Integer,
        ForeignKey("counterparties.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("trade_date", Date, nullable=False),
    Column("direction", String(10), nullable=False),  # 'Buy' or 'Sell'
    Column("quantity", Numeric(15, 4), nullable=False),
    Column("price_per_unit", Numeric(19, 6), nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
)

shipments_table = Table(
    "shipments",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "transport_asset_id",
        Integer,
        ForeignKey("transport_assets.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("carrier_id", Integer, ForeignKey("carriers.id", ondelete="RESTRICT"), nullable=False),
    Column(
        "origin_location_id",
        Integer,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "destination_location_id",
        Integer,
        ForeignKey("locations.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("estimated_arrival", Date, nullable=False),
    Column("actual_arrival", Date),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
)

deliveries_table = Table(
    "deliveries",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("trade_id", Integer, ForeignKey("trades.id", ondelete="RESTRICT"), nullable=False),
    Column("location_id", Integer, ForeignKey("locations.id", ondelete="RESTRICT"), nullable=False),
    Column("shipment_id", Integer, ForeignKey("shipments.id", ondelete="RESTRICT"), nullable=False),
    Column("delivered_quantity", Float, nullable=False),
    Column("delivery_date", Date),
    Column("status", String(50), nullable=False, server_default="Pending"),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
)
