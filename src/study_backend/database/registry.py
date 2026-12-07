"""Module to store central registry that ensures all SQLAlchemy tables are bound to MetaData."""

from study_backend.database.auth_models.users import users_table
from study_backend.database.metadata import metadata
from study_backend.database.models import (
    logistics,
    parties,
    products,
    transactions,
)

__all__ = [
    "logistics",
    "metadata",
    "parties",
    "products",
    "transactions",
    "users_table",
]
