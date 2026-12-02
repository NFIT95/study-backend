"""Module to store database logistics models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import Column, DateTime, ForeignKey, Identity, Integer, Numeric, String, Table, func
from sqlalchemy.dialects.postgresql import JSONB

from study_backend.database.metadata import metadata

transport_modes_table = Table(
    "transport_modes",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the transport mode.",
    ),
    Column(
        "name",
        String(50),
        unique=True,
        nullable=False,
        comment="Standardized name of the transport mode (e.g., Maritime, Road, Rail, Pipeline).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),  # pylint: disable=not-callable
        nullable=False,
        comment="Timestamp of when the transport mode was first added to the system.",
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

transport_assets_table = Table(
    "transport_assets",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the transport asset.",
    ),
    Column(
        "transport_mode_id",
        Integer,
        ForeignKey("oltp.transport_modes.id", ondelete="RESTRICT"),
        nullable=False,
        comment="Foreign key linking the asset to its specific transport mode (e.g., Maritime, Road).",
    ),
    Column(
        "name",
        String(255),
        nullable=False,
        comment="Common or operational name of the asset (e.g., vessel name 'Ever Given', fleet ID 'T-104').",
    ),
    Column(
        "registration_number",
        String(100),
        unique=True,
        comment="Official unique registration identifier (e.g., IMO number for vessels, license plate for road freight).",
    ),
    Column(
        "capacity",
        Numeric(15, 4),
        comment="Maximum load capacity of the asset. The implied unit typically depends on the mode (e.g., metric tons, cubic meters).",
    ),
    Column(
        "specifications",
        JSONB,
        nullable=True,
        comment="Stores mode-specific technical attributes as JSON key/value pairs, supporting typed values and nested structures (e.g., {'axle_count': 5, 'hazmat_certified': true, 'compartments': [...]}).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),  # pylint: disable=not-callable
        nullable=False,
        comment="Timestamp of when the transport asset was first added to the system.",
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

carriers_table = Table(
    "carriers",
    metadata,
    Column(
        "id",
        Integer,
        Identity(start=1),
        primary_key=True,
        comment="Unique internal identifier for the carrier.",
    ),
    Column(
        "name",
        String(255),
        unique=True,
        nullable=False,
        comment="Official legal name of the carrier company (e.g., Maersk, BNSF Railway).",
    ),
    Column(
        "contact_info",
        String(500),
        comment="Primary contact details for the carrier's operations or dispatch (e.g., phone, email, or address).",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=func.now(),  # pylint: disable=not-callable
        nullable=False,
        comment="Timestamp of when the carrier was first added to the system.",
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
