"""Module to store Pydantic models for API endpoints!"""

from pydantic import BaseModel, Field


class InputSingleTableQuery(BaseModel):
    """Payload for get_all_records_from_one_table"""

    table_name: str
    select_cols: list[str] = Field(..., description="List of columns to select from the table.")


class InputTransportAssetEnriched(BaseModel):
    """Payload for get_transport_asset_enriched"""

    select_cols: list[list[str]] = Field(
        ...,
        description="Lists of cols to select. Expected order: [transport_modes, transport_assets].",
    )
    registration_number_filter_values: list[str] | None = Field(
        default=None, description="Values of registration_number to filter for."
    )
    created_at_filter_values: list[str] | None = Field(
        default=None, description="Values of created_at dates to filter for."
    )


class InputTradeEnriched(BaseModel):
    """Payload for get_trades_enriched"""

    select_cols: list[list[str]] = Field(
        ...,
        description="Lists of cols to select. Expected order: [trades, products, counterparties].",
    )
    direction_filter_values: list[str] | None = Field(
        default=None, description="Values of trade direction (e.g., 'buy', 'sell') to filter for."
    )
    counterparty_id_filter_values: list[int] | None = Field(
        default=None, description="Values of counterparty_id to filter for."
    )


class InputDeliveryEnriched(BaseModel):
    """Payload for get_deliveries_enriched"""

    select_cols: list[list[str]] = Field(
        ...,
        description="Lists of cols to select. Expected order: [deliveries, trades, locations, shipments].",
    )
    status_filter_values: list[str] | None = Field(
        default=None, description="Values of delivery status to filter for."
    )
    delivery_date_filter_values: list[str] | None = Field(
        default=None, description="Values of delivery dates to filter for."
    )


class InputProductEnriched(BaseModel):
    """Payload for get_product_enriched"""

    select_cols: list[list[str]] = Field(
        ...,
        description="Lists of cols to select. Expected order: [products, commodities, unit_of_measures].",
    )
    ticker_filter_values: list[str] | None = Field(
        default=None, description="Values of product ticker to filter for."
    )
    grade_code_filter_values: list[str] | None = Field(
        default=None, description="Values of product grade_code to filter for."
    )
