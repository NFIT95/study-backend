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

ENRICHED_TRADES_CACHE_TABLE = "oltp.trades_oltp.products_oltp.counterparties"
ENRICHED_DELIVERIES_CACHE_TABLE = "oltp.deliveries_oltp.trades_oltp.locations_oltp.shipments"

ENRICHED_CACHE_DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "oltp.trades": (ENRICHED_TRADES_CACHE_TABLE, ENRICHED_DELIVERIES_CACHE_TABLE),
    "oltp.products": (ENRICHED_TRADES_CACHE_TABLE,),
    "oltp.counterparties": (ENRICHED_TRADES_CACHE_TABLE,),
    "oltp.deliveries": (ENRICHED_DELIVERIES_CACHE_TABLE,),
    "oltp.locations": (ENRICHED_DELIVERIES_CACHE_TABLE,),
    "oltp.shipments": (ENRICHED_DELIVERIES_CACHE_TABLE,),
}
