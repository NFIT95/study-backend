"""Shared fixtures and factories for router-level unit tests."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, create_autospec
from uuid import UUID

import jwt
import pytest
from sqlalchemy import Column, DateTime, Integer, MetaData, Numeric, String, Table

from study_backend.dependencies import limiter
from study_backend.routers.v1.auth.dependencies import AuthQueryService, UserRecord
from study_backend.routers.v1.auth.queries import UserInDB
from study_backend.routers.v1.queries import QueryService

TEST_JWT_SECRET = "test-jwt-secret-key-at-least-32-bytes-long!"
TEST_JWT_ALGORITHM = "HS256"


@pytest.fixture
def sample_user_uuid() -> UUID:
    """Provides a deterministic UUID for test user records and tokens.

    Returns:
        UUID: A fixed UUIDv4-formatted identifier.
    """
    return UUID("11111111-2222-3333-4444-555555555555")


@pytest.fixture
def make_user_record(sample_user_uuid: UUID) -> Callable[..., UserRecord]:
    """Provides a factory for building ``UserRecord`` instances.

    Args:
        sample_user_uuid: Default user UUID applied when none is specified.

    Returns:
        Callable[..., UserRecord]: A factory accepting optional overrides for
        ``user_uuid``, ``username``, ``is_active``, and ``created_at``.
    """

    def _factory(
        *,
        user_uuid: UUID | None = None,
        username: str = "test_user",
        is_active: bool = True,
        created_at: datetime | None = None,
    ) -> UserRecord:
        return UserRecord(
            user_uuid=user_uuid or sample_user_uuid,
            username=username,
            is_active=is_active,
            created_at=created_at or datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
        )

    return _factory


@pytest.fixture
def make_jwt_token() -> Callable[..., str]:
    """Provides a factory for encoding signed JWTs for authentication tests.

    Returns:
        Callable[..., str]: A factory accepting a claims payload and optional
        ``secret_key`` and ``algorithm`` overrides, returning an encoded JWT.
    """

    def _factory(
        payload: dict[str, Any],
        *,
        secret_key: str = TEST_JWT_SECRET,
        algorithm: str = TEST_JWT_ALGORITHM,
    ) -> str:
        return jwt.encode(payload, secret_key, algorithm=algorithm)

    return _factory


@pytest.fixture
def mock_auth_service() -> MagicMock:
    """Creates a spec-enforced mock of ``AuthQueryService``.

    Returns:
        MagicMock: An autospec mock conforming to the ``AuthQueryService``
        interface.
    """
    return create_autospec(AuthQueryService, instance=True)


@pytest.fixture
def make_user_in_db(sample_user_uuid: UUID) -> Callable[..., UserInDB]:
    """Provides a factory for building ``UserInDB`` instances.

    Args:
        sample_user_uuid: Default user UUID applied when none is specified.

    Returns:
        Callable[..., UserInDB]: A factory accepting optional overrides for
        ``user_uuid``, ``username``, ``hashed_password``, ``is_active``, and
        ``created_at``.
    """

    def _factory(
        *,
        user_uuid: UUID | None = None,
        username: str = "test_user",
        hashed_password: str = "$argon2id$v=19$m=65536,t=3,p=4$fakehash",
        is_active: bool = True,
        created_at: datetime | None = None,
    ) -> UserInDB:
        return UserInDB(
            user_uuid=user_uuid or sample_user_uuid,
            username=username,
            hashed_password=hashed_password,
            is_active=is_active,
            created_at=created_at or datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
        )

    return _factory


@pytest.fixture(autouse=True)
def disable_rate_limiter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Disables the ``slowapi`` rate limiter for isolated router unit tests.

    Args:
        monkeypatch: Pytest fixture used to disable ``limiter.enabled``.
    """
    monkeypatch.setattr(limiter, "enabled", False)


@pytest.fixture
def oltp_metadata() -> MetaData:
    """Creates an isolated SQLAlchemy ``MetaData`` registry with OLTP tables.

    Includes ``oltp.trades`` and ``oltp.deliveries`` (with ``updated_at``) as
    well as ``oltp.products``, ``oltp.counterparties``, ``oltp.locations``, and
    ``oltp.shipments`` (without ``updated_at``) so both update paths can be
    exercised offline.

    Returns:
        MetaData: A ``MetaData`` instance populated with OLTP table schemas.
    """
    md = MetaData()
    Table(
        "trades",
        md,
        Column("id", Integer, primary_key=True),
        Column("product_id", Integer, nullable=False),
        Column("counterparty_id", Integer, nullable=False),
        Column("direction", String, nullable=False),
        Column("quantity", Numeric, nullable=False),
        Column("price", Numeric, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=True),
        schema="oltp",
    )
    Table(
        "products",
        md,
        Column("id", Integer, primary_key=True),
        Column("name", String, nullable=False),
        Column("category", String, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        schema="oltp",
    )
    Table(
        "counterparties",
        md,
        Column("id", Integer, primary_key=True),
        Column("name", String, nullable=False),
        Column("country", String, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        schema="oltp",
    )
    Table(
        "deliveries",
        md,
        Column("id", Integer, primary_key=True),
        Column("trade_id", Integer, nullable=False),
        Column("location_id", Integer, nullable=False),
        Column("shipment_id", Integer, nullable=False),
        Column("status", String, nullable=False),
        Column("delivery_date", String, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=True),
        schema="oltp",
    )
    Table(
        "locations",
        md,
        Column("id", Integer, primary_key=True),
        Column("name", String, nullable=False),
        Column("city", String, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        schema="oltp",
    )
    Table(
        "shipments",
        md,
        Column("id", Integer, primary_key=True),
        Column("tracking_number", String, nullable=False),
        Column("carrier", String, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        schema="oltp",
    )
    return md


@pytest.fixture
def mock_query_service() -> MagicMock:
    """Creates a spec-enforced mock of ``QueryService`` for router tests.

    Returns:
        MagicMock: An autospec mock conforming to the ``QueryService``
        interface.
    """
    return create_autospec(QueryService, instance=True)
