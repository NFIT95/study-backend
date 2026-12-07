"""Module to store configs focused on the db!"""

from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

CSVS_LOAD_ORDER: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("users", "users.csv", ("username",)),
    ("commodities", "commodities.csv", ("id",)),
    ("units_of_measure", "units_of_measure.csv", ("id",)),
    ("counterparties", "counterparties.csv", ("id",)),
    ("carriers", "carriers.csv", ("id",)),
    ("locations", "locations.csv", ("id",)),
    ("transport_modes", "transport_modes.csv", ("id",)),
    ("products", "products.csv", ("id",)),
    ("transport_assets", "transport_assets.csv", ("id",)),
    ("trades", "trades.csv", ("id", "trade_date")),
    (
        "shipments",
        "shipments.csv",
        (
            "id",
            "actual_arrival",
        ),
    ),
    (
        "deliveries",
        "deliveries.csv",
        (
            "id",
            "delivery_date",
        ),
    ),
)

DATA_TYPE_CONVERTERS: dict[type, Callable[[str], Any]] = {
    bool: lambda v: v.lower() in {"true", "1", "yes"},
    int: int,
    float: float,
    Decimal: Decimal,
    datetime: datetime.fromisoformat,
    date: date.fromisoformat,
    UUID: UUID,
}
