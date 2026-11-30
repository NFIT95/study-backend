"""Module to store Pydantic models for API endpoints!"""

from datetime import datetime
from typing import Annotated, TypeAlias

from pydantic import BaseModel, Field, StringConstraints, ValidationInfo, field_validator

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
