"""Module to store database products models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Table, func

from study_backend.models import metadata

commodities_table = Table(
    "commodities",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(50), unique=True, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    Column("updated_at", DateTime(timezone=True), onupdate=func.now(), nullable=True),  # pylint: disable=not-callable
    schema="oltp",
)

units_of_measure_table = Table(
    "units_of_measure",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("code", String(10), unique=True, nullable=False),
    Column("description", String(100)),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    Column("updated_at", DateTime(timezone=True), onupdate=func.now(), nullable=True),  # pylint: disable=not-callable
    schema="oltp",
)

products_table = Table(
    "products",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "commodity_id",
        Integer,
        ForeignKey("oltp.commodities.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column(
        "default_unit_id",
        Integer,
        ForeignKey("oltp.units_of_measure.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("name", String(100), nullable=False),
    Column("grade_code", String(50)),
    Column("ticker", String(20), unique=True),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    Column("updated_at", DateTime(timezone=True), onupdate=func.now(), nullable=True),  # pylint: disable=not-callable
    schema="oltp",
)
