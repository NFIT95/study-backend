"""Module to store database logistics models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Table, func

from study_backend.models import metadata

transport_modes_table = Table(
    "transport_modes",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(50), unique=True, nullable=False),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    Column("updated_at", DateTime(timezone=True), onupdate=func.now(), nullable=True),  # pylint: disable=not-callable
    schema="oltp",
)

carriers_table = Table(
    "carriers",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(255), unique=True, nullable=False),
    Column("contact_info", String(500)),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    Column("updated_at", DateTime(timezone=True), onupdate=func.now(), nullable=True),  # pylint: disable=not-callable
    schema="oltp",
)

transport_assets_table = Table(
    "transport_assets",
    metadata,
    Column("id", Integer, primary_key=True),
    Column(
        "transport_mode_id",
        Integer,
        ForeignKey("oltp.transport_modes.id", ondelete="RESTRICT"),
        nullable=False,
    ),
    Column("name", String(255), nullable=False),
    Column("registration_number", String(100), unique=True),
    Column("capacity", Float),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    Column("updated_at", DateTime(timezone=True), onupdate=func.now(), nullable=True),  # pylint: disable=not-callable
    schema="oltp",
)
