"""Module to store database seeding helpers for integration tests against the ``oltp`` schema."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

TABLES: dict[str, str] = {
    "commodity": "oltp.commodities",
    "unit_of_measure": "oltp.units_of_measure",
    "product": "oltp.products",
    "counterparty": "oltp.counterparties",
    "carrier": "oltp.carriers",
    "location": "oltp.locations",
    "transport_mode": "oltp.transport_modes",
    "transport_asset": "oltp.transport_assets",
    "trade": "oltp.trades",
    "shipment": "oltp.shipments",
    "delivery": "oltp.deliveries",
    "user": "oltp.users",
}


def _utc_now() -> datetime:
    """Returns the current timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def _hash_password(password: str) -> str:
    """Hashes a plaintext password using the application's password hasher.

    Replace this helper's body with your app's hashing function (for example,
    ``from study_backend.auth.security import hash_password``) if it uses a
    different algorithm or configuration.
    """
    from pwdlib import PasswordHash

    return PasswordHash.recommended().hash(password)


async def _insert_returning(
    conn: AsyncConnection,
    table_key: str,
    values: dict[str, Any],
) -> dict[str, Any]:
    """Inserts a row into an ``oltp`` table, commits, and returns the inserted row."""
    table_name = TABLES[table_key]
    columns = ", ".join(values.keys())
    placeholders = ", ".join(f":{col}" for col in values)
    stmt = text(f"INSERT INTO {table_name} ({columns}) VALUES ({placeholders}) RETURNING *")
    result = await conn.execute(stmt, values)
    row = dict(result.mappings().one())
    await conn.commit()
    return row


# ---------------------------------------------------------------------------
# 1. Product & Measurement Master Data
# ---------------------------------------------------------------------------


async def seed_commodity(
    conn: AsyncConnection,
    *,
    input_id: int = 1,
    name: str = "Crude Oil",
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``COMMODITY`` row and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "commodity",
        {
            "id": input_id,
            "name": name,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


async def seed_unit_of_measure(
    conn: AsyncConnection,
    *,
    code: str = "BBL",
    description: str = "Barrel",
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``UNIT_OF_MEASURE`` row and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "unit_of_measure",
        {
            "code": code,
            "description": description,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


async def seed_product(
    conn: AsyncConnection,
    *,
    commodity_id: int,
    default_unit_id: int,
    name: str = "Brent Crude",
    grade_code: str = "BRENT-01",
    ticker: str = "BRN",
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``PRODUCT`` row and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "product",
        {
            "commodity_id": commodity_id,
            "default_unit_id": default_unit_id,
            "name": name,
            "grade_code": grade_code,
            "ticker": ticker,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


# ---------------------------------------------------------------------------
# 2. Parties & Locations Master Data
# ---------------------------------------------------------------------------


async def seed_counterparty(
    conn: AsyncConnection,
    *,
    name: str = "Acme Trading Ltd",
    counterparty_type: str = "BUYER",
    status: str = "ACTIVE",
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``COUNTERPARTY`` row and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "counterparty",
        {
            "name": name,
            "type": counterparty_type,
            "status": status,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


async def seed_carrier(
    conn: AsyncConnection,
    *,
    name: str = "North Sea Logistics",
    contact_info: str = "ops@northsealogistics.example",
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``CARRIER`` row and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "carrier",
        {
            "name": name,
            "contact_info": contact_info,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


async def seed_location(
    conn: AsyncConnection,
    *,
    name: str = "Rotterdam Terminal",
    region: str = "EMEA",
    capacity: Decimal | float = Decimal("100000.00"),
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``LOCATION`` row and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "location",
        {
            "name": name,
            "region": region,
            "capacity": capacity,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


# ---------------------------------------------------------------------------
# 3. Transport Master Data
# ---------------------------------------------------------------------------


async def seed_transport_mode(
    conn: AsyncConnection,
    *,
    name: str = "VESSEL",
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``TRANSPORT_MODE`` row and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "transport_mode",
        {
            "name": name,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


async def seed_transport_asset(
    conn: AsyncConnection,
    *,
    transport_mode_id: int,
    name: str = "MV Atlantic Star",
    registration_number: str = "IMO-9000001",
    capacity: Decimal | float = Decimal("50000.00"),
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``TRANSPORT_ASSET`` row and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "transport_asset",
        {
            "transport_mode_id": transport_mode_id,
            "name": name,
            "registration_number": registration_number,
            "capacity": capacity,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


# ---------------------------------------------------------------------------
# 4. Transactional Data (Append-Only Events)
# ---------------------------------------------------------------------------


async def seed_trade(
    conn: AsyncConnection,
    *,
    product_id: int,
    counterparty_id: int,
    trade_date: date = date(2026, 1, 15),
    direction: str = "BUY",
    quantity: Decimal | float = Decimal("1000.00"),
    price_per_unit: Decimal | float = Decimal("78.50"),
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts an append-only ``TRADE`` row and returns the created record."""
    return await _insert_returning(
        conn,
        "trade",
        {
            "product_id": product_id,
            "counterparty_id": counterparty_id,
            "trade_date": trade_date,
            "direction": direction,
            "quantity": quantity,
            "price_per_unit": price_per_unit,
            "created_at": created_at or _utc_now(),
        },
    )


async def seed_shipment(
    conn: AsyncConnection,
    *,
    transport_asset_id: int,
    carrier_id: int,
    origin_location_id: int,
    destination_location_id: int,
    estimated_arrival: date = date(2026, 1, 25),
    actual_arrival: date | None = date(2026, 1, 26),
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts an append-only ``SHIPMENT`` row and returns the created record."""
    return await _insert_returning(
        conn,
        "shipment",
        {
            "transport_asset_id": transport_asset_id,
            "carrier_id": carrier_id,
            "origin_location_id": origin_location_id,
            "destination_location_id": destination_location_id,
            "estimated_arrival": estimated_arrival,
            "actual_arrival": actual_arrival,
            "created_at": created_at or _utc_now(),
        },
    )


async def seed_delivery(
    conn: AsyncConnection,
    *,
    trade_id: int,
    location_id: int,
    shipment_id: int,
    delivered_quantity: Decimal | float = Decimal("1000.00"),
    delivery_date: date = date(2026, 1, 26),
    status: str = "COMPLETED",
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts an append-only ``DELIVERY`` row and returns the created record."""
    return await _insert_returning(
        conn,
        "delivery",
        {
            "trade_id": trade_id,
            "location_id": location_id,
            "shipment_id": shipment_id,
            "delivered_quantity": delivered_quantity,
            "delivery_date": delivery_date,
            "status": status,
            "created_at": created_at or _utc_now(),
        },
    )


# ---------------------------------------------------------------------------
# 5. System & Security Data
# ---------------------------------------------------------------------------


async def seed_user(
    conn: AsyncConnection,
    *,
    username: str = "integration_tester",
    password: str = "StrongPassword123!",
    hashed_password: str | None = None,
    is_active: bool = True,
    created_at: datetime | None = None,
    updated_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a ``USER`` row with a hashed password and returns the created record."""
    now = _utc_now()
    return await _insert_returning(
        conn,
        "user",
        {
            "username": username,
            "hashed_password": hashed_password or _hash_password(password),
            "is_active": is_active,
            "created_at": created_at or now,
            "updated_at": updated_at or created_at or now,
        },
    )


# ---------------------------------------------------------------------------
# Composite Graph Helpers
# ---------------------------------------------------------------------------


async def seed_trade_graph(
    conn: AsyncConnection,
    *,
    suffix: str = "1",
    trade_date: date = date(2026, 1, 15),
    direction: str = "BUY",
    quantity: Decimal | float = Decimal("1000.00"),
    price_per_unit: Decimal | float = Decimal("78.50"),
    created_at: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Seeds a referentially valid commodity -> unit -> product + counterparty -> trade graph.

    Args:
        conn: Active async database connection.
        suffix: Disambiguating suffix appended to unique names/codes when called
            multiple times within the same test.
        trade_date: Trade execution date.
        direction: Trade direction (for example, ``"BUY"`` or ``"SELL"``).
        quantity: Traded quantity.
        price_per_unit: Price per unit.
        created_at: Optional explicit UTC timestamp for the trade row.

    Returns:
        dict[str, dict[str, Any]]: Mapping of entity keys to inserted row dicts.
    """
    commodity = await seed_commodity(conn, name=f"Crude Oil {suffix}")
    unit = await seed_unit_of_measure(
        conn,
        code=f"BBL{suffix}",
        description=f"Barrel {suffix}",
    )
    product = await seed_product(
        conn,
        commodity_id=commodity["id"],
        default_unit_id=unit["id"],
        name=f"Brent Crude {suffix}",
        grade_code=f"BRENT-{suffix}",
        ticker=f"BRN{suffix}",
    )
    counterparty = await seed_counterparty(conn, name=f"Acme Trading {suffix}")
    trade = await seed_trade(
        conn,
        product_id=product["id"],
        counterparty_id=counterparty["id"],
        trade_date=trade_date,
        direction=direction,
        quantity=quantity,
        price_per_unit=price_per_unit,
        created_at=created_at,
    )
    return {
        "commodity": commodity,
        "unit_of_measure": unit,
        "product": product,
        "counterparty": counterparty,
        "trade": trade,
    }


async def seed_delivery_graph(
    conn: AsyncConnection,
    *,
    suffix: str = "1",
) -> dict[str, dict[str, Any]]:
    """Seeds a complete, referentially valid trade -> shipment -> delivery graph.

    Args:
        conn: Active async database connection.
        suffix: Disambiguating suffix appended to unique names/codes when called
            multiple times within the same test.

    Returns:
        dict[str, dict[str, Any]]: Mapping of entity keys to inserted row dicts.
    """
    trade_graph = await seed_trade_graph(conn, suffix=suffix)
    carrier = await seed_carrier(conn, name=f"North Sea Logistics {suffix}")
    origin = await seed_location(
        conn,
        name=f"Aberdeen Port {suffix}",
        region="UK",
    )
    destination = await seed_location(
        conn,
        name=f"Rotterdam Terminal {suffix}",
        region="EMEA",
    )
    transport_mode = await seed_transport_mode(conn, name=f"VESSEL-{suffix}")
    transport_asset = await seed_transport_asset(
        conn,
        transport_mode_id=transport_mode["id"],
        name=f"MV Atlantic Star {suffix}",
        registration_number=f"IMO-90000{suffix}",
    )
    shipment = await seed_shipment(
        conn,
        transport_asset_id=transport_asset["id"],
        carrier_id=carrier["id"],
        origin_location_id=origin["id"],
        destination_location_id=destination["id"],
    )
    delivery = await seed_delivery(
        conn,
        trade_id=trade_graph["trade"]["id"],
        location_id=destination["id"],
        shipment_id=shipment["id"],
    )
    return {
        **trade_graph,
        "carrier": carrier,
        "origin_location": origin,
        "destination_location": destination,
        "transport_mode": transport_mode,
        "transport_asset": transport_asset,
        "shipment": shipment,
        "delivery": delivery,
    }
