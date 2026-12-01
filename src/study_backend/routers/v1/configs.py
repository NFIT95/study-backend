"""Module to store API focused configs!"""

ALLOWED_TABLES: tuple[str, ...] = (
    "oltp.transport_modes",
    "oltp.transport_assets",
    "oltp.carriers",
    "oltp.counterparties",
    "oltp.locations",
    "oltp.commodities",
    "oltp.units_of_measure",
    "oltp.products",
    "oltp.trades",
    "oltp.shipments",
    "oltp.deliveries",
)

PROTECTED_COLUMNS_FOR_INSERT: frozenset[str] = frozenset({"id", "created_at", "updated_at"})
