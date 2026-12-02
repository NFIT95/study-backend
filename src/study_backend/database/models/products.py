"""Module to store database products models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import Column, DateTime, ForeignKey, Identity, Integer, String, Table, func

from study_backend.database.metadata import metadata

commodities_table = Table(
    "commodities",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the commodity.",
    ),
    Column(
        "name",
        String(50),
        unique=True,
        nullable=False,
        comment="Standardized name of the traded commodity (e.g., Brent Crude, Hard Red Winter Wheat, Copper).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),  # pylint: disable=not-callable
        nullable=False,
        comment="Timestamp of when the commodity was first added to the system.",
    ),
    Column(
        "updated_at",
        DateTime(timezone=True),
        onupdate=func.now(),  # pylint: disable=not-callable
        nullable=True,
        comment="Timestamp of the most recent modification to this record.",
    ),
    schema="oltp",
)

units_of_measure_table = Table(
    "units_of_measure",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the unit of measure.",
    ),
    Column(
        "code",
        String(10),
        unique=True,
        nullable=False,
        comment="Standardized short code or abbreviation for the unit (e.g., MT, BBL, MMBtu, GAL).",
    ),
    Column(
        "description",
        String(100),
        comment="Full descriptive name of the unit of measure (e.g., Metric Tons, Barrels, Million British Thermal Units).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),  # pylint: disable=not-callable
        nullable=False,
        comment="Timestamp of when the unit of measure was first added to the system.",
    ),
    Column(
        "updated_at",
        DateTime(timezone=True),
        onupdate=func.now(),  # pylint: disable=not-callable
        nullable=True,
        comment="Timestamp of the most recent modification to this record.",
    ),
    schema="oltp",
)

products_table = Table(
    "products",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the specific product.",
    ),
    Column(
        "commodity_id",
        Integer,
        ForeignKey("oltp.commodities.id", ondelete="RESTRICT"),
        nullable=False,
        comment="Foreign key linking the product to its broad commodity category (e.g., linking 'Heating Oil' to the 'Crude Oil' parent commodity).",
    ),
    Column(
        "default_unit_id",
        Integer,
        ForeignKey("oltp.units_of_measure.id", ondelete="RESTRICT"),
        nullable=False,
        comment="Foreign key defining the standard unit of measure used for pricing and logistics of this product (e.g., BBL for oil, MT for grains).",
    ),
    Column(
        "name",
        String(100),
        nullable=False,
        comment="Standardized market name of the specific product being traded (e.g., Ultra Low Sulfur Diesel, Arab Light, Hard Red Winter Wheat).",
    ),
    Column(
        "grade_code",
        String(50),
        comment="Industry-standard specification or quality grade code for the product (e.g., API gravity classifications, sulfur content limits).",
    ),
    Column(
        "ticker",
        String(20),
        unique=True,
        comment="Unique market trading symbol or exchange ticker used to price this product (e.g., CL for WTI Crude, HO for Heating Oil).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),  # pylint: disable=not-callable
        nullable=False,
        comment="Timestamp of when the product was first added to the system.",
    ),
    Column(
        "updated_at",
        DateTime(timezone=True),
        onupdate=func.now(),  # pylint: disable=not-callable
        nullable=True,
        comment="Timestamp of the most recent modification to this record.",
    ),
    schema="oltp",
)
