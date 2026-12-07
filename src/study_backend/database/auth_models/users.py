"""Module to store database auth models for oltp workloads!"""
# pylint: disable=duplicate-code

from sqlalchemy import Boolean, Column, DateTime, Integer, String, Table, Uuid, text, true
from sqlalchemy.sql.functions import now

from study_backend.database.metadata import metadata

users_table = Table(
    "users",
    metadata,
    Column(
        "id",
        Integer,
        primary_key=True,
        comment="Unique internal identifier for the user.",
    ),
    Column(
        "user_uuid",
        Uuid,
        unique=True,
        nullable=False,
        comment="A universally unique identifier for the user, used for external references.",
        server_default=text("gen_random_uuid()"),
    ),
    Column(
        "username",
        String(255),
        unique=True,
        nullable=False,
        comment="The unique login name or email address of the user.",
    ),
    Column(
        "hashed_password",
        String(255),
        nullable=False,
        comment="The securely hashed representation of the user's password. Never store plaintext.",
    ),
    Column(
        "is_active",
        Boolean,
        server_default=true(),
        nullable=False,
        comment="Flag indicating if the user can log in and use the API.",
    ),
    Column(
        "created_at",
        DateTime(timezone=True),
        server_default=now(),
        nullable=False,
        comment="Timestamp of when the user account was created.",
    ),
    Column(
        "updated_at",
        DateTime(timezone=True),
        onupdate=now(),
        nullable=True,
        comment="Timestamp of the most recent modification to this record.",
    ),
    schema="oltp",
)
