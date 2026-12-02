"""Module to store database parties models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import Column, DateTime, Identity, Integer, Numeric, String, Table, func

from study_backend.database.metadata import metadata

counterparties_table = Table(
    "counterparties",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the counterparty.",
    ),
    Column(
        "name",
        String(255),
        unique=True,
        nullable=False,
        comment="Official legal name of the trading partner or entity (e.g., Cargill, Glencore, local supplier).",
    ),
    Column(
        "type",
        String(50),
        nullable=False,
        comment="Classification of the counterparty's role in the market (e.g., Buyer, Seller, Broker, Producer).",
    ),
    Column(
        "status",
        String(50),
        nullable=False,
        server_default="Active",
        comment="Current onboarding or trading status (e.g., Active, Suspended, In Review, Blacklisted).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),  # pylint: disable=not-callable
        nullable=False,
        comment="Timestamp of when the counterparty was first added to the system.",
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

locations_table = Table(
    "locations",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the location.",
    ),
    Column(
        "name",
        String(255),
        unique=True,
        nullable=False,
        comment="Standardized name of the physical location or facility (e.g., Port of Rotterdam, Cushing Tank Farm, Houston Terminal).",
    ),
    Column(
        "region",
        String(100),
        nullable=False,
        comment="Geographic or operational region for reporting and logistics routing (e.g., US Gulf Coast, ARA, APAC).",
    ),
    Column(
        "capacity",
        Numeric(15, 4),
        comment="Total storage or holding capacity at the location. The implied unit typically depends on the primary commodity stored (e.g., barrels for liquids, metric tons for dry bulk).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),  # pylint: disable=not-callable
        nullable=False,
        comment="Timestamp of when the location was first added to the system.",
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
