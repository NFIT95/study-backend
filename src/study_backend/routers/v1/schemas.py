"""Module to store Pydantic models for API endpoints!"""

from datetime import datetime
from typing import Annotated, Any, TypeAlias

from pydantic import BaseModel, Field, StringConstraints, ValidationInfo, field_validator

from study_backend.routers.v1.configs import PROTECTED_COLUMNS_FOR_INSERT

ValidColumnName: TypeAlias = Annotated[  # noqa: UP040
    str,
    StringConstraints(
        min_length=1,
        max_length=63,
        pattern=r"^[a-z_][a-z0-9_]*$",
    ),
]


class CursorPaginationParams(BaseModel):
    limit: int = Field(default=100, ge=1, le=1000)
    cursor: datetime | None = Field(
        default=None,
        description="A record timestamp (ISO 8601 format). Leave empty for the first page.",
    )


class InputSelectCols(BaseModel):
    """Payload for get_all_records_from_one_table"""

    select_cols: list[ValidColumnName] = Field(
        ..., min_length=1, max_length=63, description="List of columns to select from the table."
    )

    @field_validator("select_cols")
    @classmethod
    def prevent_duplicates(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            error_msg: str = "Duplicate column names are not allowed in the request."
            raise ValueError(error_msg)
        return values


class InputTradeEnriched(BaseModel):
    """Query parameters for get_trades_enriched."""

    trades_to_select_cols: list[str] = Field(
        ...,
        min_length=1,
        max_length=63,
        description="Columns to select from the trades table (must include created_at).",
    )
    products_to_select_cols: list[str] = Field(
        default_factory=list,
        max_length=63,
        description="Columns to select from the products table.",
    )
    counterparty_to_select_cols: list[str] = Field(
        default_factory=list,
        max_length=63,
        description="Columns to select from the counterparties table.",
    )
    direction_filter_values: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=63,
        description="List of direction values to filter trades by.",
    )
    counterparty_id_filter_values: list[int] | None = Field(
        default=None,
        min_length=1,
        description="List of counterparty IDs to filter trades by.",
    )

    @field_validator(
        "trades_to_select_cols",
        "products_to_select_cols",
        "counterparty_to_select_cols",
        "direction_filter_values",
        "counterparty_id_filter_values",
    )
    @classmethod
    def prevent_duplicates(
        cls, values: list[str] | list[int] | None, info: ValidationInfo
    ) -> list[str] | list[int] | None:
        if values is not None and len(values) != len(set(values)):
            error_msg: str = f"Duplicate values are not allowed for '{info.field_name}'."
            raise ValueError(error_msg)
        return values


class InputDeliveryEnriched(BaseModel):
    """Query parameters for fetching enriched delivery records."""

    deliveries_to_select_cols: list[str] = Field(
        ...,
        min_length=1,
        description="Columns to select from the deliveries table.",
        examples=[["id", "status", "delivery_date", "created_at"]],
    )
    trades_to_select_cols: list[str] = Field(
        default_factory=list,
        description="Columns to select from the trades table.",
        examples=[["id", "direction"]],
    )
    locations_to_select_cols: list[str] = Field(
        default_factory=list,
        description="Columns to select from the locations table.",
        examples=[["id", "name"]],
    )
    shipments_to_select_cols: list[str] = Field(
        default_factory=list,
        description="Columns to select from the shipments table.",
        examples=[["id", "status"]],
    )
    status_filter_values: list[str] | None = Field(
        default=None,
        description="Optional delivery status values to filter by.",
        examples=[["delivered", "in_transit"]],
    )
    delivery_date_filter_values: list[str] | None = Field(
        default=None,
        description="Optional delivery dates to filter by.",
        examples=[["2026-01-15"]],
    )

    @field_validator(
        "deliveries_to_select_cols",
        "trades_to_select_cols",
        "locations_to_select_cols",
        "shipments_to_select_cols",
    )
    @classmethod
    def validate_select_cols(cls, cols: list[str]) -> list[str]:
        """Ensure selected column names are non-empty and contain no duplicates."""
        cleaned: list[str] = [col.strip() for col in cols]
        if any(not col for col in cleaned):
            error_msg: str = "Column names cannot be empty or whitespace."
            raise ValueError(error_msg)
        if len(cleaned) != len(set(cleaned)):
            error_msg: str = "Duplicate column names are not allowed."
            raise ValueError(error_msg)
        return cleaned

    @field_validator("status_filter_values", "delivery_date_filter_values")
    @classmethod
    def validate_filter_values(cls, values: list[str] | None) -> list[str] | None:
        """Ensure optional filter lists are non-empty and contain no duplicates."""
        if values is None:
            return None
        cleaned: list[str] = [value.strip() for value in values]
        if any(not value for value in cleaned):
            error_msg: str = "Filter values cannot be empty or whitespace."
            raise ValueError(error_msg)
        if len(cleaned) != len(set(cleaned)):
            error_msg: str = "Duplicate filter values are not allowed."
            raise ValueError(error_msg)
        return cleaned


class InputInsertRecords(BaseModel):
    """Request body for inserting one or more records into a table."""

    records: list[dict[str, Any]] = Field(
        min_length=1,
        max_length=1000,
        description="List of records to insert. All records must share the same column keys.",
        examples=[[{"name": "Widget A", "price": 19.99}]],
    )

    @field_validator("records")
    @classmethod
    def validate_records(cls, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Ensure records are non-empty, exclude protected columns, and share identical keys."""
        if any(not record for record in records):
            error_msg: str = "Each record must contain at least one column."
            raise ValueError(error_msg)

        expected_keys: set[str] = set(records[0].keys())
        forbidden_cols: set[str] = expected_keys & PROTECTED_COLUMNS_FOR_INSERT
        if forbidden_cols:
            sorted_cols: str = ", ".join(sorted(forbidden_cols))
            error_msg: str = f"Cannot manually set server-managed columns: {sorted_cols}."
            raise ValueError(error_msg)

        if any(set(record.keys()) != expected_keys for record in records[1:]):
            error_msg: str = "All records in a batch must have the exact same keys."
            raise ValueError(error_msg)

        return records


class InputUpdateRecord(BaseModel):
    """Request body for updating a single record in a table."""

    record: dict[str, Any] = Field(
        description="Column-value pairs to update on the target record.",
        examples=[{"name": "Widget A", "price": 24.99}],
    )

    @field_validator("record")
    @classmethod
    def validate_record(cls, record: dict[str, Any]) -> dict[str, Any]:
        """Ensure the update payload is non-empty and excludes protected columns."""
        if not record:
            error_msg: str = "Update payload must contain at least one column."
            raise ValueError(error_msg)

        forbidden_cols: set[str] = set(record.keys()) & PROTECTED_COLUMNS_FOR_INSERT
        if forbidden_cols:
            sorted_cols: str = ", ".join(sorted(forbidden_cols))
            error_msg: str = f"Cannot manually update server-managed columns: {sorted_cols}."
            raise ValueError(error_msg)

        return record
