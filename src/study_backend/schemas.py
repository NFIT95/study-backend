"""Module to store Pydantic models for API endpoints!"""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, field_validator

ValidColumnName = Annotated[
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


# class InputTransportAssetEnriched(BaseModel):
#     """Payload for get_transport_asset_enriched"""

#     select_cols: list[list[str]] = Field(
#         ...,
#         description="Lists of cols to select. Expected order: [transport_modes, transport_assets].",
#     )
#     registration_number_filter_values: list[str] | None = Field(
#         default=None, description="Values of registration_number to filter for."
#     )
#     created_at_filter_values: list[str] | None = Field(
#         default=None, description="Values of created_at dates to filter for."
#     )


# class InputTradeEnriched(BaseModel):
#     """Payload for get_trades_enriched"""

#     select_cols: list[list[str]] = Field(
#         ...,
#         description="Lists of cols to select. Expected order: [trades, products, counterparties].",
#     )
#     direction_filter_values: list[str] | None = Field(
#         default=None, description="Values of trade direction (e.g., 'buy', 'sell') to filter for."
#     )
#     counterparty_id_filter_values: list[int] | None = Field(
#         default=None, description="Values of counterparty_id to filter for."
#     )


# class InputDeliveryEnriched(BaseModel):
#     """Payload for get_deliveries_enriched"""

#     select_cols: list[list[str]] = Field(
#         ...,
#         description="Lists of cols to select. Expected order: [deliveries, trades, locations, shipments].",
#     )
#     status_filter_values: list[str] | None = Field(
#         default=None, description="Values of delivery status to filter for."
#     )
#     delivery_date_filter_values: list[str] | None = Field(
#         default=None, description="Values of delivery dates to filter for."
#     )


# class InputProductEnriched(BaseModel):
#     """Payload for get_product_enriched"""

#     select_cols: list[list[str]] = Field(
#         ...,
#         description="Lists of cols to select. Expected order: [products, commodities, unit_of_measures].",
#     )
#     ticker_filter_values: list[str] | None = Field(
#         default=None, description="Values of product ticker to filter for."
#     )
#     grade_code_filter_values: list[str] | None = Field(
#         default=None, description="Values of product grade_code to filter for."
#     )
