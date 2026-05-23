"""Module to store database parties models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import Column, DateTime, Float, Integer, String, Table, func

from study_backend.models import metadata

counterparties_table = Table(
    "counterparties",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(255), unique=True, nullable=False),
    Column("type", String(50), nullable=False),
    Column("status", String(50), nullable=False, server_default="Active"),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    Column("updated_at", DateTime(timezone=True), onupdate=func.now(), nullable=True),  # pylint: disable=not-callable
    schema="oltp",
)

locations_table = Table(
    "locations",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(255), unique=True, nullable=False),
    Column("region", String(100), nullable=False),
    Column("capacity", Float),
    Column("created_at", DateTime(timezone=True), server_default=func.now(), nullable=False),  # pylint: disable=not-callable
    Column("updated_at", DateTime(timezone=True), onupdate=func.now(), nullable=True),  # pylint: disable=not-callable
    schema="oltp",
)
