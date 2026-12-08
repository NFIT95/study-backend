"""Module to store unit tests for v1 enriched trades and deliveries router endpoints."""

from collections.abc import Callable
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException, Request, status

from study_backend.exceptions import ResourceNotFoundError
from study_backend.routers.v1 import router_trades as trades_router_module
from study_backend.routers.v1.auth.schemas import UserRecord
from study_backend.routers.v1.router_trades import (
    get_deliveries_enriched,
    get_trades_enriched,
)


@pytest.fixture
def stub_ensure_created_at(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Stubs ``ensure_created_at_in_select_cols`` on ``router_trades`` for isolation.

    Args:
        monkeypatch: Pytest fixture used to replace the validator helper on the router module.

    Returns:
        MagicMock: Spy mock for ``ensure_created_at_in_select_cols``.
    """
    mock_ensure_created_at = MagicMock()
    monkeypatch.setattr(
        trades_router_module,
        "ensure_created_at_in_select_cols",
        mock_ensure_created_at,
    )
    return mock_ensure_created_at


async def test_get_trades_enriched_returns_paginated_response(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_ensure_created_at: MagicMock,
) -> None:
    """Verifies ``limit + 1`` fetch slices to ``limit`` and sets ``next_cursor`` from ``trades_created_at``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_ensure_created_at: Spy mock for ``ensure_created_at_in_select_cols``.
    """
    t1 = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 3, 1, 10, 5, 0, tzinfo=UTC)
    t3 = datetime(2026, 3, 1, 10, 10, 0, tzinfo=UTC)
    cursor = datetime(2026, 3, 1, 9, 0, 0, tzinfo=UTC)

    mock_query_service.get_trades_enriched.return_value = [
        {"trades_id": 1, "products_name": "Brent", "trades_created_at": t1},
        {"trades_id": 2, "products_name": "WTI", "trades_created_at": t2},
        {"trades_id": 3, "products_name": "LNG", "trades_created_at": t3},
    ]

    db_request = SimpleNamespace(
        trades_to_select_cols=["id", "created_at"],
        products_to_select_cols=["name"],
        counterparty_to_select_cols=["name"],
        direction_filter_values=["BUY"],
        counterparty_id_filter_values=[1, 2],
    )

    result = await get_trades_enriched(
        request=make_request(path="/v1/get_trades_records_enriched"),
        db_request=db_request,
        pagination=SimpleNamespace(limit=2, cursor=cursor),
        service=mock_query_service,
        current_user=make_user_record(),
    )

    stub_ensure_created_at.assert_called_once_with(["id", "created_at"])
    mock_query_service.get_trades_enriched.assert_awaited_once_with(
        trades_to_select_cols=["id", "created_at"],
        products_to_select_cols=["name"],
        counterparty_to_select_cols=["name"],
        direction_filter_values=["BUY"],
        counterparty_id_filter_values=[1, 2],
        limit=3,
        cursor=cursor,
    )
    assert result == {
        "data": [
            {"trades_id": 1, "products_name": "Brent", "trades_created_at": t1},
            {"trades_id": 2, "products_name": "WTI", "trades_created_at": t2},
        ],
        "metadata": {
            "limit": 2,
            "next_cursor": t2.isoformat(),
        },
    }


@pytest.mark.usefixtures("stub_ensure_created_at")
async def test_get_trades_enriched_sets_none_cursor_on_final_page(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
) -> None:
    """Verifies ``next_cursor`` is ``None`` when fewer than ``limit + 1`` trade rows return.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
    """
    t1 = datetime(2026, 3, 1, 10, 0, 0, tzinfo=UTC)
    mock_query_service.get_trades_enriched.return_value = [
        {"trades_id": 1, "trades_created_at": t1},
    ]

    db_request = SimpleNamespace(
        trades_to_select_cols=["id", "created_at"],
        products_to_select_cols=[],
        counterparty_to_select_cols=[],
        direction_filter_values=None,
        counterparty_id_filter_values=None,
    )

    result = await get_trades_enriched(
        request=make_request(path="/v1/get_trades_records_enriched"),
        db_request=db_request,
        pagination=SimpleNamespace(limit=5, cursor=None),
        service=mock_query_service,
        current_user=make_user_record(),
    )

    assert result == {
        "data": [{"trades_id": 1, "trades_created_at": t1}],
        "metadata": {
            "limit": 5,
            "next_cursor": None,
        },
    }


@pytest.mark.usefixtures("stub_ensure_created_at")
async def test_get_trades_enriched_handles_empty_results(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
) -> None:
    """Verifies an empty service result returns an empty ``data`` list and ``None`` cursor.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
    """
    mock_query_service.get_trades_enriched.return_value = []
    db_request = SimpleNamespace(
        trades_to_select_cols=["id", "created_at"],
        products_to_select_cols=[],
        counterparty_to_select_cols=[],
        direction_filter_values=["SELL"],
        counterparty_id_filter_values=None,
    )

    result = await get_trades_enriched(
        request=make_request(path="/v1/get_trades_records_enriched"),
        db_request=db_request,
        pagination=SimpleNamespace(limit=10, cursor=None),
        service=mock_query_service,
        current_user=make_user_record(),
    )

    assert result == {
        "data": [],
        "metadata": {
            "limit": 10,
            "next_cursor": None,
        },
    }


async def test_get_trades_enriched_propagates_validation_error_before_query(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_ensure_created_at: MagicMock,
) -> None:
    """Verifies missing ``created_at`` validation failure aborts before querying ``QueryService``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_ensure_created_at: Spy mock for ``ensure_created_at_in_select_cols``.
    """
    stub_ensure_created_at.side_effect = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="The 'created_at' column must be included in the select_cols!",
    )
    db_request = SimpleNamespace(
        trades_to_select_cols=["id"],
        products_to_select_cols=[],
        counterparty_to_select_cols=[],
        direction_filter_values=None,
        counterparty_id_filter_values=None,
    )

    with pytest.raises(HTTPException) as exc_info:
        await get_trades_enriched(
            request=make_request(path="/v1/get_trades_records_enriched"),
            db_request=db_request,
            pagination=SimpleNamespace(limit=10, cursor=None),
            service=mock_query_service,
            current_user=make_user_record(),
        )

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    mock_query_service.get_trades_enriched.assert_not_awaited()


@pytest.mark.usefixtures("stub_ensure_created_at")
async def test_get_trades_enriched_propagates_service_error(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
) -> None:
    """Verifies domain exceptions raised by ``QueryService.get_trades_enriched`` propagate.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
    """
    mock_query_service.get_trades_enriched.side_effect = ResourceNotFoundError("Invalid column")
    db_request = SimpleNamespace(
        trades_to_select_cols=["id", "created_at"],
        products_to_select_cols=["unknown_col"],
        counterparty_to_select_cols=[],
        direction_filter_values=None,
        counterparty_id_filter_values=None,
    )

    with pytest.raises(ResourceNotFoundError, match="Invalid column"):
        await get_trades_enriched(
            request=make_request(path="/v1/get_trades_records_enriched"),
            db_request=db_request,
            pagination=SimpleNamespace(limit=10, cursor=None),
            service=mock_query_service,
            current_user=make_user_record(),
        )


async def test_get_deliveries_enriched_returns_paginated_response(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_ensure_created_at: MagicMock,
) -> None:
    """Verifies ``limit + 1`` fetch slices to ``limit`` and sets ``next_cursor`` from ``deliveries_created_at``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_ensure_created_at: Spy mock for ``ensure_created_at_in_select_cols``.
    """
    t1 = datetime(2026, 3, 2, 8, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 3, 2, 8, 15, 0, tzinfo=UTC)
    t3 = datetime(2026, 3, 2, 8, 30, 0, tzinfo=UTC)
    cursor = datetime(2026, 3, 2, 7, 0, 0, tzinfo=UTC)

    mock_query_service.get_deliveries_enriched.return_value = [
        {"deliveries_id": 10, "locations_name": "Rotterdam", "deliveries_created_at": t1},
        {"deliveries_id": 11, "locations_name": "Houston", "deliveries_created_at": t2},
        {"deliveries_id": 12, "locations_name": "Cushing", "deliveries_created_at": t3},
    ]

    db_request = SimpleNamespace(
        deliveries_to_select_cols=["id", "status", "created_at"],
        trades_to_select_cols=["id", "direction"],
        locations_to_select_cols=["name"],
        shipments_to_select_cols=["id"],
        status_filter_values=["delivered"],
        delivery_date_filter_values=["2026-03-02"],
    )

    result = await get_deliveries_enriched(
        request=make_request(path="/v1/get_deliveries_records_enriched"),
        db_request=db_request,
        pagination=SimpleNamespace(limit=2, cursor=cursor),
        service=mock_query_service,
        current_user=make_user_record(),
    )

    stub_ensure_created_at.assert_called_once_with(["id", "status", "created_at"])
    mock_query_service.get_deliveries_enriched.assert_awaited_once_with(
        deliveries_to_select_cols=["id", "status", "created_at"],
        trades_to_select_cols=["id", "direction"],
        locations_to_select_cols=["name"],
        shipments_to_select_cols=["id"],
        status_filter_values=["delivered"],
        delivery_date_filter_values=["2026-03-02"],
        limit=3,
        cursor=cursor,
    )
    assert result == {
        "data": [
            {"deliveries_id": 10, "locations_name": "Rotterdam", "deliveries_created_at": t1},
            {"deliveries_id": 11, "locations_name": "Houston", "deliveries_created_at": t2},
        ],
        "metadata": {
            "limit": 2,
            "next_cursor": t2.isoformat(),
        },
    }


@pytest.mark.usefixtures("stub_ensure_created_at")
async def test_get_deliveries_enriched_sets_none_cursor_on_final_page(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
) -> None:
    """Verifies ``next_cursor`` is ``None`` when fewer than ``limit + 1`` delivery rows return.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
    """
    t1 = datetime(2026, 3, 2, 8, 0, 0, tzinfo=UTC)
    mock_query_service.get_deliveries_enriched.return_value = [
        {"deliveries_id": 10, "deliveries_created_at": t1},
    ]

    db_request = SimpleNamespace(
        deliveries_to_select_cols=["id", "created_at"],
        trades_to_select_cols=[],
        locations_to_select_cols=[],
        shipments_to_select_cols=[],
        status_filter_values=None,
        delivery_date_filter_values=None,
    )

    result = await get_deliveries_enriched(
        request=make_request(path="/v1/get_deliveries_records_enriched"),
        db_request=db_request,
        pagination=SimpleNamespace(limit=5, cursor=None),
        service=mock_query_service,
        current_user=make_user_record(),
    )

    assert result == {
        "data": [{"deliveries_id": 10, "deliveries_created_at": t1}],
        "metadata": {
            "limit": 5,
            "next_cursor": None,
        },
    }


@pytest.mark.usefixtures("stub_ensure_created_at")
async def test_get_deliveries_enriched_handles_empty_results(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
) -> None:
    """Verifies an empty service result returns an empty ``data`` list and ``None`` cursor.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
    """
    mock_query_service.get_deliveries_enriched.return_value = []
    db_request = SimpleNamespace(
        deliveries_to_select_cols=["id", "created_at"],
        trades_to_select_cols=[],
        locations_to_select_cols=[],
        shipments_to_select_cols=[],
        status_filter_values=["in_transit"],
        delivery_date_filter_values=None,
    )

    result = await get_deliveries_enriched(
        request=make_request(path="/v1/get_deliveries_records_enriched"),
        db_request=db_request,
        pagination=SimpleNamespace(limit=10, cursor=None),
        service=mock_query_service,
        current_user=make_user_record(),
    )

    assert result == {
        "data": [],
        "metadata": {
            "limit": 10,
            "next_cursor": None,
        },
    }


async def test_get_deliveries_enriched_propagates_validation_error_before_query(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
    stub_ensure_created_at: MagicMock,
) -> None:
    """Verifies missing ``created_at`` validation failure aborts before querying ``QueryService``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
        stub_ensure_created_at: Spy mock for ``ensure_created_at_in_select_cols``.
    """
    stub_ensure_created_at.side_effect = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="The 'created_at' column must be included in the select_cols!",
    )
    db_request = SimpleNamespace(
        deliveries_to_select_cols=["id"],
        trades_to_select_cols=[],
        locations_to_select_cols=[],
        shipments_to_select_cols=[],
        status_filter_values=None,
        delivery_date_filter_values=None,
    )

    with pytest.raises(HTTPException) as exc_info:
        await get_deliveries_enriched(
            request=make_request(path="/v1/get_deliveries_records_enriched"),
            db_request=db_request,
            pagination=SimpleNamespace(limit=10, cursor=None),
            service=mock_query_service,
            current_user=make_user_record(),
        )

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    mock_query_service.get_deliveries_enriched.assert_not_awaited()


@pytest.mark.usefixtures("stub_ensure_created_at")
async def test_get_deliveries_enriched_propagates_service_error(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
    mock_query_service: MagicMock,
) -> None:
    """Verifies domain exceptions raised by ``QueryService.get_deliveries_enriched`` propagate.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_query_service: Autospec ``QueryService`` mock.
    """
    mock_query_service.get_deliveries_enriched.side_effect = ResourceNotFoundError("Invalid column")
    db_request = SimpleNamespace(
        deliveries_to_select_cols=["id", "created_at"],
        trades_to_select_cols=[],
        locations_to_select_cols=["bad_col"],
        shipments_to_select_cols=[],
        status_filter_values=None,
        delivery_date_filter_values=None,
    )

    with pytest.raises(ResourceNotFoundError, match="Invalid column"):
        await get_deliveries_enriched(
            request=make_request(path="/v1/get_deliveries_records_enriched"),
            db_request=db_request,
            pagination=SimpleNamespace(limit=10, cursor=None),
            service=mock_query_service,
            current_user=make_user_record(),
        )
