"""Module to store Pydantic models for API endpoints!"""

from datetime import datetime
from typing import Annotated, TypeAlias

from pydantic import BaseModel, Field, StringConstraints, field_validator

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


class InputTradeEnrichFilterCols(BaseModel):
    """Payload for get_trades_enriched"""

    direction_filter_values: list[str] = Field(
        ...,
        min_length=1,
        max_length=63,
        description="List of direction values to filter for a table.",
    )

    counterparty_id_filter_values: list[int] = Field(
        ..., description="List of ids to filter enriched trades query for."
    )

    @field_validator("direction_filter_values")
    @classmethod
    def prevent_direction_filter_duplicates(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            error_msg: str = "Duplicate direction filter values are not allowed in the request."
            raise ValueError(error_msg)
        return values

    @field_validator("counterparty_id_filter_values")
    @classmethod
    def prevent_counterparty_id_duplicates(cls, values: list[str]) -> list[str]:
        if len(values) != len(set(values)):
            error_msg: str = (
                "Duplicate counterparty id filter values are not allowed in the request."
            )
            raise ValueError(error_msg)
        return values
