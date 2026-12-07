"""Module to store reusable PostgreSQL seed helpers for integration tests."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.routers.v1.auth.utils import get_password_hash


async def seed_user(
    conn: AsyncConnection,
    username: str = "test_user",
    password: str = "StrongTestPassword123!",
    is_active: bool = True,
    user_uuid: UUID | None = None,
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a user into ``oltp.users`` with a real Argon2 password hash.

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        username: Unique username for login.
        password: Plaintext password to hash before inserting.
        is_active: Whether the account is active.
        user_uuid: Optional deterministic UUID; generates a new ``uuid4`` if omitted.
        created_at: Optional creation timestamp; defaults to current UTC time.

    Returns:
        dict[str, Any]: The inserted user row mapping.
    """
    uid = user_uuid or uuid4()
    ts = created_at or datetime.now(UTC)
    hashed_password = get_password_hash(password)

    result = await conn.execute(
        text(
            """
            INSERT INTO oltp.users (user_uuid, username, hashed_password, is_active, created_at)
            VALUES (:user_uuid, :username, :hashed_password, :is_active, :created_at)
            RETURNING *
            """
        ),
        {
            "user_uuid": uid,
            "username": username,
            "hashed_password": hashed_password,
            "is_active": is_active,
            "created_at": ts,
        },
    )
    row = dict(result.mappings().one())
    await conn.commit()
    return row


async def seed_product(
    conn: AsyncConnection,
    *,
    name: str = "Power",
    category: str = "Energy",
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a row into ``oltp.products``.

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        name: Product name.
        category: Product category.
        created_at: Optional creation timestamp; defaults to current UTC time.

    Returns:
        dict[str, Any]: The inserted product row mapping.
    """
    ts = created_at or datetime.now(UTC)
    result = await conn.execute(
        text(
            """
            INSERT INTO oltp.products (name, category, created_at)
            VALUES (:name, :category, :created_at)
            RETURNING *
            """
        ),
        {"name": name, "category": category, "created_at": ts},
    )
    row = dict(result.mappings().one())
    await conn.commit()
    return row


async def seed_counterparty(
    conn: AsyncConnection,
    *,
    name: str = "Acme Energy Ltd",
    country: str = "UK",
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a row into ``oltp.counterparties``.

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        name: Counterparty name.
        country: Counterparty country code or name.
        created_at: Optional creation timestamp; defaults to current UTC time.

    Returns:
        dict[str, Any]: The inserted counterparty row mapping.
    """
    ts = created_at or datetime.now(UTC)
    result = await conn.execute(
        text(
            """
            INSERT INTO oltp.counterparties (name, country, created_at)
            VALUES (:name, :country, :created_at)
            RETURNING *
            """
        ),
        {"name": name, "country": country, "created_at": ts},
    )
    row = dict(result.mappings().one())
    await conn.commit()
    return row


async def seed_location(
    conn: AsyncConnection,
    *,
    name: str = "Rotterdam Hub",
    city: str = "Rotterdam",
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a row into ``oltp.locations``.

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        name: Location display name.
        city: City name.
        created_at: Optional creation timestamp; defaults to current UTC time.

    Returns:
        dict[str, Any]: The inserted location row mapping.
    """
    ts = created_at or datetime.now(UTC)
    result = await conn.execute(
        text(
            """
            INSERT INTO oltp.locations (name, city, created_at)
            VALUES (:name, :city, :created_at)
            RETURNING *
            """
        ),
        {"name": name, "city": city, "created_at": ts},
    )
    row = dict(result.mappings().one())
    await conn.commit()
    return row


async def seed_shipment(
    conn: AsyncConnection,
    *,
    tracking_number: str = "TRK-0001",
    carrier: str = "Maersk",
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a row into ``oltp.shipments``.

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        tracking_number: Unique shipment tracking identifier.
        carrier: Shipping carrier name.
        created_at: Optional creation timestamp; defaults to current UTC time.

    Returns:
        dict[str, Any]: The inserted shipment row mapping.
    """
    ts = created_at or datetime.now(UTC)
    result = await conn.execute(
        text(
            """
            INSERT INTO oltp.shipments (tracking_number, carrier, created_at)
            VALUES (:tracking_number, :carrier, :created_at)
            RETURNING *
            """
        ),
        {"tracking_number": tracking_number, "carrier": carrier, "created_at": ts},
    )
    row = dict(result.mappings().one())
    await conn.commit()
    return row


async def seed_trade(
    conn: AsyncConnection,
    *,
    product_id: int,
    counterparty_id: int,
    direction: str = "BUY",
    quantity: Decimal = Decimal("100.00"),
    price: Decimal = Decimal("45.50"),
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a row into ``oltp.trades`` referencing existing product and counterparty IDs.

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        product_id: Foreign key referencing ``oltp.products.id``.
        counterparty_id: Foreign key referencing ``oltp.counterparties.id``.
        direction: Trade direction (e.g., ``"BUY"`` or ``"SELL"``).
        quantity: Trade quantity.
        price: Unit trade price.
        created_at: Optional creation timestamp; defaults to current UTC time.

    Returns:
        dict[str, Any]: The inserted trade row mapping.
    """
    ts = created_at or datetime.now(UTC)
    result = await conn.execute(
        text(
            """
            INSERT INTO oltp.trades (
                product_id, counterparty_id, direction, quantity, price, created_at
            )
            VALUES (
                :product_id, :counterparty_id, :direction, :quantity, :price, :created_at
            )
            RETURNING *
            """
        ),
        {
            "product_id": product_id,
            "counterparty_id": counterparty_id,
            "direction": direction,
            "quantity": quantity,
            "price": price,
            "created_at": ts,
        },
    )
    row = dict(result.mappings().one())
    await conn.commit()
    return row


async def seed_delivery(
    conn: AsyncConnection,
    *,
    trade_id: int,
    location_id: int,
    shipment_id: int,
    status: str = "DELIVERED",
    delivery_date: str = "2026-03-01",
    created_at: datetime | None = None,
) -> dict[str, Any]:
    """Inserts a row into ``oltp.deliveries`` referencing trade, location, and shipment IDs.

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        trade_id: Foreign key referencing ``oltp.trades.id``.
        location_id: Foreign key referencing ``oltp.locations.id``.
        shipment_id: Foreign key referencing ``oltp.shipments.id``.
        status: Delivery status string.
        delivery_date: ISO date string for the delivery.
        created_at: Optional creation timestamp; defaults to current UTC time.

    Returns:
        dict[str, Any]: The inserted delivery row mapping.
    """
    ts = created_at or datetime.now(UTC)
    result = await conn.execute(
        text(
            """
            INSERT INTO oltp.deliveries (
                trade_id, location_id, shipment_id, status, delivery_date, created_at
            )
            VALUES (
                :trade_id, :location_id, :shipment_id, :status, :delivery_date, :created_at
            )
            RETURNING *
            """
        ),
        {
            "trade_id": trade_id,
            "location_id": location_id,
            "shipment_id": shipment_id,
            "status": status,
            "delivery_date": delivery_date,
            "created_at": ts,
        },
    )
    row = dict(result.mappings().one())
    await conn.commit()
    return row


async def seed_trade_graph(
    conn: AsyncConnection,
    *,
    direction: str = "BUY",
    price: Decimal = Decimal("45.50"),
    created_at: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Seeds a complete product -> counterparty -> trade FK graph.

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        direction: Trade direction.
        price: Unit trade price.
        created_at: Optional creation timestamp applied to the trade row.

    Returns:
        dict[str, dict[str, Any]]: Mapping with ``"product"``, ``"counterparty"``,
        and ``"trade"`` row dictionaries.
    """
    product = await seed_product(conn)
    counterparty = await seed_counterparty(conn)
    trade = await seed_trade(
        conn,
        product_id=product["id"],
        counterparty_id=counterparty["id"],
        direction=direction,
        price=price,
        created_at=created_at,
    )
    return {"product": product, "counterparty": counterparty, "trade": trade}


async def seed_delivery_graph(
    conn: AsyncConnection,
    *,
    status: str = "DELIVERED",
    delivery_date: str = "2026-03-01",
    created_at: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Seeds the full delivery FK chain (product, counterparty, trade, location, shipment, delivery).

    Args:
        conn: Active asynchronous SQLAlchemy connection.
        status: Delivery status string.
        delivery_date: ISO delivery date string.
        created_at: Optional creation timestamp applied to the delivery row.

    Returns:
        dict[str, dict[str, Any]]: Mapping containing every seeded parent and child row.
    """
    trade_graph = await seed_trade_graph(conn)
    location = await seed_location(conn)
    shipment = await seed_shipment(conn)
    delivery = await seed_delivery(
        conn,
        trade_id=trade_graph["trade"]["id"],
        location_id=location["id"],
        shipment_id=shipment["id"],
        status=status,
        delivery_date=delivery_date,
        created_at=created_at,
    )
    return {
        **trade_graph,
        "location": location,
        "shipment": shipment,
        "delivery": delivery,
    }
