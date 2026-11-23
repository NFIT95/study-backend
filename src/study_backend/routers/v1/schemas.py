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


class InputSingleTableQuery(BaseModel):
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
