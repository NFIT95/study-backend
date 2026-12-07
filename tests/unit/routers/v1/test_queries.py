"""Module to store unit tests for v1 metadata input validation and QueryService operations."""

import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import MagicMock

import orjson
import pytest
from sqlalchemy import MetaData
from sqlalchemy.exc import DataError, IntegrityError, StatementError

from study_backend.routers.v1.queries import (
    InvalidRecordDataError,
    QueryMetadataInputsChecker,
    QueryService,
    RecordConflictError,
    RecordNotFoundError,
    ResourceNotFoundError,
)
from study_backend.routers.v1.queries_utils import (
    generate_cache_key,
    get_select_cols_and_filters,
    set_orjson_dtype_default,
)


@pytest.fixture
def query_service(
    mock_async_connection: MagicMock,
    oltp_metadata: MetaData,
    mock_redis_client: MagicMock,
) -> QueryService:
    """Provides a ``QueryService`` wired with offline connection, metadata, and Redis mocks.

    Args:
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        oltp_metadata: Isolated ``MetaData`` containing OLTP table schemas.
        mock_redis_client: Autospec ``Redis`` client mock.

    Returns:
        QueryService: Configured service instance under test.
    """
    return QueryService(
        connection=mock_async_connection,
        metadata=oltp_metadata,
        redis_client=mock_redis_client,
    )


async def _async_row_stream(rows: list[dict[str, Any]]) -> AsyncIterator[dict[str, Any]]:
    """Yields row dictionaries asynchronously to simulate SQLAlchemy ``AsyncResult.mappings()``.

    Args:
        rows: Sequence of row dictionaries to yield in order.

    Yields:
        dict[str, Any]: Each row mapping dictionary.
    """
    for row in rows:
        yield row


# ---------------------------------------------------------------------------
# QueryMetadataInputsChecker tests
# ---------------------------------------------------------------------------


def test_metadata_checker_passes_for_valid_tables_and_columns(
    oltp_metadata: MetaData,
) -> None:
    """Verifies valid table names and column lists pass without raising.

    Args:
        oltp_metadata: Isolated ``MetaData`` containing OLTP table schemas.
    """
    checker = QueryMetadataInputsChecker(
        metadata=oltp_metadata,
        table_names=["oltp.trades", "oltp.products"],
        select_cols=[["id", "direction", "price"], ["id", "name"]],
    )

    checker.check_query_metadata_inputs()


def test_metadata_checker_raises_when_table_missing(
    oltp_metadata: MetaData,
) -> None:
    """Verifies a missing table name raises ``ResourceNotFoundError`` listing available tables.

    Args:
        oltp_metadata: Isolated ``MetaData`` containing OLTP table schemas.
    """
    checker = QueryMetadataInputsChecker(
        metadata=oltp_metadata,
        table_names=["oltp.trades", "oltp.unknown_table"],
        select_cols=[["id"], ["id"]],
    )

    with pytest.raises(ResourceNotFoundError) as exc_info:
        checker.check_if_tables_are_in_metadata()

    error_message = str(exc_info.value)
    assert "Table 'oltp.unknown_table' not found." in error_message
    assert "oltp.trades" in error_message


def test_metadata_checker_raises_when_table_and_column_list_lengths_differ(
    oltp_metadata: MetaData,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies mismatched ``table_names`` and ``select_cols`` lengths raise and log an error.

    Args:
        oltp_metadata: Isolated ``MetaData`` containing OLTP table schemas.
        caplog: Pytest fixture used to capture emitted log records.
    """
    checker = QueryMetadataInputsChecker(
        metadata=oltp_metadata,
        table_names=["oltp.trades", "oltp.products"],
        select_cols=[["id"]],
    )

    with caplog.at_level(logging.ERROR, logger="study_backend.routers.v1.queries"):
        with pytest.raises(
            ResourceNotFoundError,
            match="table_names and select_cols MUST have the same length!",
        ):
            checker.check_if_select_cols_are_in_table()

    assert "table_names and select_cols MUST have the same length!" in caplog.messages


def test_metadata_checker_raises_when_columns_not_in_table(
    oltp_metadata: MetaData,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies unknown column names raise ``ResourceNotFoundError`` and log an error.

    Args:
        oltp_metadata: Isolated ``MetaData`` containing OLTP table schemas.
        caplog: Pytest fixture used to capture emitted log records.
    """
    checker = QueryMetadataInputsChecker(
        metadata=oltp_metadata,
        table_names=["oltp.products"],
        select_cols=[["id", "nonexistent_col", "another_bad_col"]],
    )

    with caplog.at_level(logging.ERROR, logger="study_backend.routers.v1.queries"):
        with pytest.raises(ResourceNotFoundError) as exc_info:
            checker.check_query_metadata_inputs()

    expected = (
        "Invalid columns requested for table 'oltp.products': nonexistent_col, another_bad_col"
    )
    assert str(exc_info.value) == expected
    assert expected in caplog.messages


# ---------------------------------------------------------------------------
# QueryService.get_all_records_from_one_table tests
# ---------------------------------------------------------------------------


async def test_get_all_records_from_one_table_rejects_invalid_metadata_before_io(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
) -> None:
    """Verifies invalid table or column inputs fail before touching Redis or PostgreSQL.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
    """
    with pytest.raises(ResourceNotFoundError):
        await query_service.get_all_records_from_one_table(
            table_name="oltp.products",
            select_cols=["id", "bad_column"],
        )

    mock_redis_client.get.assert_not_awaited()
    mock_async_connection.execute.assert_not_awaited()


async def test_get_all_records_from_one_table_cache_hit_skips_db(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
) -> None:
    """Verifies a Redis cache hit returns cached rows without executing SQL.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
    """
    cached_rows = [{"id": 1, "name": "Power"}, {"id": 2, "name": "Gas"}]
    expected_key = generate_cache_key(["id", "name"], 100, None, "oltp.products")
    mock_redis_client.get.return_value = orjson.dumps(cached_rows)

    result = await query_service.get_all_records_from_one_table(
        table_name="oltp.products",
        select_cols=["id", "name"],
        limit=100,
    )

    assert result == cached_rows
    mock_redis_client.get.assert_awaited_once_with(expected_key)
    mock_async_connection.execute.assert_not_awaited()
    mock_redis_client.setex.assert_not_awaited()


async def test_get_all_records_from_one_table_cache_miss_queries_db_and_caches(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a cache miss queries PostgreSQL, serializes ``Decimal`` values, and caches.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        caplog: Pytest fixture used to capture emitted log records.
    """
    db_rows = [{"id": 10, "price": Decimal("42.75")}]
    expected_key = generate_cache_key(["id", "price"], 50, None, "oltp.trades")
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=db_rows)

    with caplog.at_level(logging.INFO, logger="study_backend.routers.v1.queries"):
        result = await query_service.get_all_records_from_one_table(
            table_name="oltp.trades",
            select_cols=["id", "price"],
            limit=50,
        )

    assert result == db_rows
    mock_async_connection.execute.assert_awaited_once()
    compiled_sql = str(mock_async_connection.execute.await_args.args[0])
    assert "ORDER BY oltp.trades.created_at ASC" in compiled_sql
    assert "WHERE" not in compiled_sql
    mock_redis_client.setex.assert_awaited_once_with(
        name=expected_key,
        time=300,
        value=orjson.dumps(db_rows, default=set_orjson_dtype_default),
    )
    assert "CACHE MISS: retrieved oltp.trades from PostgreSQL" in caplog.messages


async def test_get_all_records_from_one_table_applies_cursor_filter(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
) -> None:
    """Verifies providing ``cursor`` adds a ``created_at > cursor`` predicate.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
    """
    cursor = datetime(2026, 2, 1, 9, 0, 0, tzinfo=UTC)
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=[])

    result = await query_service.get_all_records_from_one_table(
        table_name="oltp.products",
        select_cols=["id", "name"],
        limit=25,
        cursor=cursor,
    )

    assert result == []
    compiled_sql = str(mock_async_connection.execute.await_args.args[0])
    assert "WHERE oltp.products.created_at > :created_at_1" in compiled_sql
    assert "ORDER BY oltp.products.created_at ASC" in compiled_sql


async def test_get_all_records_from_one_table_handles_serialization_error_gracefully(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies ``TypeError`` during ``orjson.dumps`` logs a warning and still returns rows.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        caplog: Pytest fixture used to capture emitted log records.
    """
    unserializable_rows = [{"id": 1, "name": {"unserializable_set"}}]
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=unserializable_rows)

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.queries"):
        result = await query_service.get_all_records_from_one_table(
            table_name="oltp.products",
            select_cols=["id", "name"],
        )

    assert result == unserializable_rows
    mock_redis_client.setex.assert_not_awaited()
    assert any("Failed to serialize records for Redis cache:" in msg for msg in caplog.messages)


# ---------------------------------------------------------------------------
# QueryService.get_all_records_from_one_table_stream tests
# ---------------------------------------------------------------------------


async def test_get_all_records_from_one_table_stream_rejects_invalid_metadata(
    query_service: QueryService,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies invalid metadata inputs raise ``ResourceNotFoundError`` before streaming.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    with pytest.raises(ResourceNotFoundError):
        async for _ in query_service.get_all_records_from_one_table_stream(
            table_name="oltp.missing",
            select_cols=["id"],
        ):
            pass

    mock_async_connection.stream.assert_not_awaited()


async def test_get_all_records_from_one_table_stream_yields_rows_without_cursor(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies streaming yields all rows in ascending ``created_at`` order and logs completion.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        caplog: Pytest fixture used to capture emitted log records.
    """
    expected_rows = [{"id": 1, "name": "Power"}, {"id": 2, "name": "Carbon"}]
    stream_result = MagicMock()
    stream_result.mappings.return_value = _async_row_stream(expected_rows)
    mock_async_connection.stream.return_value = stream_result

    with caplog.at_level(logging.INFO, logger="study_backend.routers.v1.queries"):
        collected = [
            row
            async for row in query_service.get_all_records_from_one_table_stream(
                table_name="oltp.products",
                select_cols=["id", "name"],
            )
        ]

    assert collected == expected_rows
    mock_async_connection.stream.assert_awaited_once()
    compiled_sql = str(mock_async_connection.stream.await_args.args[0])
    assert "WHERE" not in compiled_sql
    assert "ORDER BY oltp.products.created_at ASC" in compiled_sql
    assert "SUCCESS: retrieved data from oltp.products" in caplog.messages


async def test_get_all_records_from_one_table_stream_applies_cursor_filter(
    query_service: QueryService,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies streaming with a ``cursor`` adds ``WHERE created_at > cursor``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    cursor = datetime(2026, 3, 1, 0, 0, 0, tzinfo=UTC)
    stream_result = MagicMock()
    stream_result.mappings.return_value = _async_row_stream([{"id": 5, "name": "LNG"}])
    mock_async_connection.stream.return_value = stream_result

    collected = [
        row
        async for row in query_service.get_all_records_from_one_table_stream(
            table_name="oltp.products",
            select_cols=["id", "name"],
            cursor=cursor,
        )
    ]

    assert collected == [{"id": 5, "name": "LNG"}]
    compiled_sql = str(mock_async_connection.stream.await_args.args[0])
    assert "WHERE oltp.products.created_at > :created_at_1" in compiled_sql


# ---------------------------------------------------------------------------
# QueryService.get_trades_enriched tests
# ---------------------------------------------------------------------------


async def test_get_trades_enriched_rejects_invalid_column(
    query_service: QueryService,
    mock_redis_client: MagicMock,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies an invalid column on any joined table raises ``ResourceNotFoundError``.

    Args:
        query_service: Service instance under test.
        mock_redis_client: Autospec ``Redis`` client mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    with pytest.raises(ResourceNotFoundError):
        await query_service.get_trades_enriched(
            trades_to_select_cols=["id"],
            products_to_select_cols=["invalid_product_col"],
            counterparty_to_select_cols=["name"],
        )

    mock_redis_client.get.assert_not_awaited()
    mock_async_connection.execute.assert_not_awaited()


async def test_get_trades_enriched_cache_hit_returns_cached_records(
    query_service: QueryService,
    mock_redis_client: MagicMock,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies a Redis hit for enriched trades bypasses PostgreSQL execution.

    Args:
        query_service: Service instance under test.
        mock_redis_client: Autospec ``Redis`` client mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    cached_rows = [{"trades_id": 1, "products_name": "Power", "counterparties_name": "Acme"}]
    tokens = get_select_cols_and_filters(
        [
            ("oltp.trades", ["id"]),
            ("oltp.products", ["name"]),
            ("oltp.counterparties", ["name"]),
        ],
        [("dir", "direction", ["BUY"]), ("cp", "counterparty_id", None)],
    )
    expected_key = generate_cache_key(
        tokens,
        100,
        None,
        "oltp.trades_oltp.products_oltp.counterparties",
    )
    mock_redis_client.get.return_value = orjson.dumps(cached_rows)

    result = await query_service.get_trades_enriched(
        trades_to_select_cols=["id"],
        products_to_select_cols=["name"],
        counterparty_to_select_cols=["name"],
        direction_filter_values=["BUY"],
        limit=100,
    )

    assert result == cached_rows
    mock_redis_client.get.assert_awaited_once_with(expected_key)
    mock_async_connection.execute.assert_not_awaited()


async def test_get_trades_enriched_cache_miss_joins_filters_and_caches(
    query_service: QueryService,
    mock_redis_client: MagicMock,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
) -> None:
    """Verifies cache miss builds multi-table join with filters and cursor, then caches.

    Args:
        query_service: Service instance under test.
        mock_redis_client: Autospec ``Redis`` client mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
    """
    cursor = datetime(2026, 2, 10, 12, 0, 0, tzinfo=UTC)
    db_rows = [{"trades_id": 7, "products_name": "Gas", "counterparties_country": "UK"}]
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=db_rows)

    result = await query_service.get_trades_enriched(
        trades_to_select_cols=["id"],
        products_to_select_cols=["name"],
        counterparty_to_select_cols=["country"],
        direction_filter_values=["BUY", "SELL"],
        counterparty_id_filter_values=[10, 20],
        limit=50,
        cursor=cursor,
    )

    assert result == db_rows
    compiled_sql = str(mock_async_connection.execute.await_args.args[0])
    assert "JOIN oltp.products" in compiled_sql
    assert "JOIN oltp.counterparties" in compiled_sql
    assert "oltp.trades.direction IN" in compiled_sql
    assert "oltp.trades.counterparty_id IN" in compiled_sql
    assert "oltp.trades.created_at > :created_at_1" in compiled_sql
    assert "ORDER BY oltp.trades.created_at ASC" in compiled_sql
    mock_redis_client.setex.assert_awaited_once()


async def test_get_trades_enriched_handles_serialization_error_gracefully(
    query_service: QueryService,
    mock_redis_client: MagicMock,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies ``TypeError`` during enriched trades serialization logs warning and returns rows.

    Args:
        query_service: Service instance under test.
        mock_redis_client: Autospec ``Redis`` client mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        caplog: Pytest fixture used to capture emitted log records.
    """
    bad_rows = [{"trades_id": {1}}]
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=bad_rows)

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.queries"):
        result = await query_service.get_trades_enriched(
            trades_to_select_cols=["id"],
            products_to_select_cols=["name"],
            counterparty_to_select_cols=["name"],
        )

    assert result == bad_rows
    mock_redis_client.setex.assert_not_awaited()
    assert any("Failed to serialize records for Redis cache:" in msg for msg in caplog.messages)


# ---------------------------------------------------------------------------
# QueryService.get_deliveries_enriched tests
# ---------------------------------------------------------------------------


async def test_get_deliveries_enriched_rejects_invalid_column(
    query_service: QueryService,
    mock_redis_client: MagicMock,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies an invalid column on any delivery join table raises ``ResourceNotFoundError``.

    Args:
        query_service: Service instance under test.
        mock_redis_client: Autospec ``Redis`` client mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    with pytest.raises(ResourceNotFoundError):
        await query_service.get_deliveries_enriched(
            deliveries_to_select_cols=["id"],
            trades_to_select_cols=["id"],
            locations_to_select_cols=["city"],
            shipments_to_select_cols=["nonexistent_shipment_col"],
        )

    mock_redis_client.get.assert_not_awaited()
    mock_async_connection.execute.assert_not_awaited()


async def test_get_deliveries_enriched_cache_hit_returns_cached_records(
    query_service: QueryService,
    mock_redis_client: MagicMock,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies a Redis hit for enriched deliveries returns cached data without DB access.

    Args:
        query_service: Service instance under test.
        mock_redis_client: Autospec ``Redis`` client mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    cached_rows = [{"deliveries_id": 3, "locations_city": "London"}]
    tokens = get_select_cols_and_filters(
        [
            ("oltp.deliveries", ["id"]),
            ("oltp.trades", ["direction"]),
            ("oltp.locations", ["city"]),
            ("oltp.shipments", ["carrier"]),
        ],
        [("status", "status", ["DELIVERED"]), ("date", "delivery_date", None)],
    )
    expected_key = generate_cache_key(
        tokens,
        200,
        None,
        "oltp.deliveries_oltp.trades_oltp.locations_oltp.shipments",
    )
    mock_redis_client.get.return_value = orjson.dumps(cached_rows)

    result = await query_service.get_deliveries_enriched(
        deliveries_to_select_cols=["id"],
        trades_to_select_cols=["direction"],
        locations_to_select_cols=["city"],
        shipments_to_select_cols=["carrier"],
        status_filter_values=["DELIVERED"],
        limit=200,
    )

    assert result == cached_rows
    mock_redis_client.get.assert_awaited_once_with(expected_key)
    mock_async_connection.execute.assert_not_awaited()


async def test_get_deliveries_enriched_cache_miss_joins_filters_and_caches(
    query_service: QueryService,
    mock_redis_client: MagicMock,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
) -> None:
    """Verifies cache miss executes 4-table join with filters and cursor, then caches.

    Args:
        query_service: Service instance under test.
        mock_redis_client: Autospec ``Redis`` client mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
    """
    cursor = datetime(2026, 2, 15, 8, 30, 0, tzinfo=UTC)
    db_rows = [
        {
            "deliveries_id": 11,
            "trades_direction": "BUY",
            "locations_city": "Rotterdam",
            "shipments_carrier": "Maersk",
        }
    ]
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=db_rows)

    result = await query_service.get_deliveries_enriched(
        deliveries_to_select_cols=["id"],
        trades_to_select_cols=["direction"],
        locations_to_select_cols=["city"],
        shipments_to_select_cols=["carrier"],
        status_filter_values=["IN_TRANSIT", "DELIVERED"],
        delivery_date_filter_values=["2026-02-20"],
        limit=75,
        cursor=cursor,
    )

    assert result == db_rows
    compiled_sql = str(mock_async_connection.execute.await_args.args[0])
    assert "JOIN oltp.trades" in compiled_sql
    assert "JOIN oltp.locations" in compiled_sql
    assert "JOIN oltp.shipments" in compiled_sql
    assert "oltp.deliveries.status IN" in compiled_sql
    assert "oltp.deliveries.delivery_date IN" in compiled_sql
    assert "oltp.deliveries.created_at > :created_at_1" in compiled_sql
    assert "ORDER BY oltp.deliveries.created_at ASC" in compiled_sql
    mock_redis_client.setex.assert_awaited_once()


async def test_get_deliveries_enriched_handles_serialization_error_gracefully(
    query_service: QueryService,
    mock_redis_client: MagicMock,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies ``TypeError`` during enriched deliveries serialization logs warning and returns rows.

    Args:
        query_service: Service instance under test.
        mock_redis_client: Autospec ``Redis`` client mock.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        caplog: Pytest fixture used to capture emitted log records.
    """
    bad_rows = [{"deliveries_id": {99}}]
    mock_redis_client.get.return_value = None
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=bad_rows)

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.queries"):
        result = await query_service.get_deliveries_enriched(
            deliveries_to_select_cols=["id"],
            trades_to_select_cols=["id"],
            locations_to_select_cols=["city"],
            shipments_to_select_cols=["carrier"],
        )

    assert result == bad_rows
    mock_redis_client.setex.assert_not_awaited()
    assert any("Failed to serialize records for Redis cache:" in msg for msg in caplog.messages)


# ---------------------------------------------------------------------------
# QueryService.insert_records_into_table tests
# ---------------------------------------------------------------------------


async def test_insert_records_into_table_rejects_invalid_column(
    query_service: QueryService,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies inserting unknown columns raises ``ResourceNotFoundError`` without SQL execution.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    with pytest.raises(ResourceNotFoundError):
        await query_service.insert_records_into_table(
            table_name="oltp.products",
            records=[{"name": "Coal", "unknown_col": 123}],
        )

    mock_async_connection.execute.assert_not_awaited()
    mock_async_connection.commit.assert_not_awaited()


async def test_insert_records_into_table_commits_and_returns_inserted_rows(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies ``INSERT ... RETURNING`` executes, commits, logs, and returns created rows.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        caplog: Pytest fixture used to capture emitted log records.
    """
    payload = [
        {"name": "Power", "category": "Energy"},
        {"name": "Gas", "category": "Energy"},
    ]
    returned_rows = [
        {"id": 1, "name": "Power", "category": "Energy"},
        {"id": 2, "name": "Gas", "category": "Energy"},
    ]
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=returned_rows)

    with caplog.at_level(logging.INFO, logger="study_backend.routers.v1.queries"):
        result = await query_service.insert_records_into_table(
            table_name="oltp.products",
            records=payload,
        )

    assert result == returned_rows
    compiled_sql = str(mock_async_connection.execute.await_args.args[0])
    assert "INSERT INTO oltp.products" in compiled_sql
    assert "RETURNING" in compiled_sql
    mock_async_connection.commit.assert_awaited_once()
    mock_async_connection.rollback.assert_not_awaited()
    assert "INSERT: added 2 record(s) into oltp.products" in caplog.messages


async def test_insert_records_into_table_rolls_back_and_raises_conflict_on_integrity_error(
    query_service: QueryService,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies ``IntegrityError`` triggers rollback and raises ``RecordConflictError``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    mock_async_connection.execute.side_effect = IntegrityError(
        "INSERT", {}, Exception("duplicate key")
    )

    with pytest.raises(
        RecordConflictError,
        match="Insert into 'oltp.products' violated a database constraint.",
    ):
        await query_service.insert_records_into_table(
            table_name="oltp.products",
            records=[{"name": "Power", "category": "Energy"}],
        )

    mock_async_connection.rollback.assert_awaited_once()
    mock_async_connection.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "db_error",
    [
        DataError("INSERT", {}, Exception("invalid input syntax")),
        StatementError("bad parameter", {}, {}, Exception("bind error")),
    ],
)
async def test_insert_records_into_table_rolls_back_and_raises_invalid_data_error(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    db_error: Exception,
) -> None:
    """Verifies ``DataError`` and ``StatementError`` trigger rollback and ``InvalidRecordDataError``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        db_error: SQLAlchemy data/statement exception raised during execution.
    """
    mock_async_connection.execute.side_effect = db_error

    with pytest.raises(
        InvalidRecordDataError,
        match="Invalid column data type or value format for 'oltp.products'.",
    ):
        await query_service.insert_records_into_table(
            table_name="oltp.products",
            records=[{"name": "Power", "category": "Energy"}],
        )

    mock_async_connection.rollback.assert_awaited_once()
    mock_async_connection.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# QueryService.update_record_in_table tests
# ---------------------------------------------------------------------------


async def test_update_record_in_table_rejects_invalid_column(
    query_service: QueryService,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies updating an unknown column raises ``ResourceNotFoundError`` before SQL execution.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    with pytest.raises(ResourceNotFoundError):
        await query_service.update_record_in_table(
            table_name="oltp.trades",
            record_id=1,
            record={"nonexistent": "val"},
        )

    mock_async_connection.execute.assert_not_awaited()


async def test_update_record_in_table_sets_updated_at_when_column_exists(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies tables with ``updated_at`` set ``updated_at=now()`` and commit the update.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        caplog: Pytest fixture used to capture emitted log records.
    """
    updated_row = {"id": 42, "direction": "SELL"}
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=[updated_row])

    with caplog.at_level(logging.INFO, logger="study_backend.routers.v1.queries"):
        result = await query_service.update_record_in_table(
            table_name="oltp.trades",
            record_id=42,
            record={"direction": "SELL"},
        )

    assert result == updated_row
    compiled_sql = str(mock_async_connection.execute.await_args.args[0])
    assert "UPDATE oltp.trades SET" in compiled_sql
    assert "updated_at=now()" in compiled_sql
    assert "WHERE oltp.trades.id = :id_1" in compiled_sql
    assert "RETURNING" in compiled_sql
    mock_async_connection.commit.assert_awaited_once()
    assert "UPDATE: updated id=42 in oltp.trades" in caplog.messages


async def test_update_record_in_table_omits_updated_at_when_column_absent(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
) -> None:
    """Verifies tables without ``updated_at`` do not inject ``updated_at=now()`` into ``SET``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
    """
    updated_row = {"id": 5, "name": "Updated Product"}
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=[updated_row])

    result = await query_service.update_record_in_table(
        table_name="oltp.products",
        record_id=5,
        record={"name": "Updated Product"},
    )

    assert result == updated_row
    compiled_sql = str(mock_async_connection.execute.await_args.args[0])
    assert "UPDATE oltp.products SET" in compiled_sql
    assert "updated_at" not in compiled_sql
    mock_async_connection.commit.assert_awaited_once()


async def test_update_record_in_table_raises_record_not_found_when_no_row_matched(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
) -> None:
    """Verifies empty ``RETURNING`` rows raise ``RecordNotFoundError``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
    """
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=[])

    with pytest.raises(
        RecordNotFoundError,
        match="Record with id '999' not found in 'oltp.trades'.",
    ):
        await query_service.update_record_in_table(
            table_name="oltp.trades",
            record_id=999,
            record={"direction": "BUY"},
        )

    mock_async_connection.commit.assert_awaited_once()


async def test_update_record_in_table_rolls_back_and_raises_conflict_on_integrity_error(
    query_service: QueryService,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies ``IntegrityError`` during update triggers rollback and ``RecordConflictError``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    mock_async_connection.execute.side_effect = IntegrityError(
        "UPDATE", {}, Exception("fk violation")
    )

    with pytest.raises(
        RecordConflictError,
        match="Update on 'oltp.trades' violated a database constraint.",
    ):
        await query_service.update_record_in_table(
            table_name="oltp.trades",
            record_id=1,
            record={"counterparty_id": 99999},
        )

    mock_async_connection.rollback.assert_awaited_once()
    mock_async_connection.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "db_error",
    [
        DataError("UPDATE", {}, Exception("numeric out of range")),
        StatementError("bad parameter", {}, {}, Exception("bind error")),
    ],
)
async def test_update_record_in_table_rolls_back_and_raises_invalid_data_error(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    db_error: Exception,
) -> None:
    """Verifies ``DataError`` and ``StatementError`` on update raise ``InvalidRecordDataError``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        db_error: SQLAlchemy data/statement exception raised during execution.
    """
    mock_async_connection.execute.side_effect = db_error

    with pytest.raises(
        InvalidRecordDataError,
        match="Invalid column data type or value format for 'oltp.trades'.",
    ):
        await query_service.update_record_in_table(
            table_name="oltp.trades",
            record_id=1,
            record={"price": "bad"},
        )

    mock_async_connection.rollback.assert_awaited_once()
    mock_async_connection.commit.assert_not_awaited()


# ---------------------------------------------------------------------------
# QueryService.delete_record_from_table tests
# ---------------------------------------------------------------------------


async def test_delete_record_from_table_rejects_unknown_table(
    query_service: QueryService,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies deleting from an unknown table raises ``ResourceNotFoundError`` before SQL.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    with pytest.raises(ResourceNotFoundError):
        await query_service.delete_record_from_table(
            table_name="oltp.unknown_table",
            record_id=1,
        )

    mock_async_connection.execute.assert_not_awaited()


async def test_delete_record_from_table_commits_and_returns_deleted_row(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies ``DELETE ... RETURNING`` executes, commits, logs, and returns deleted row.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
        caplog: Pytest fixture used to capture emitted log records.
    """
    deleted_row = {"id": 15, "name": "Power"}
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=[deleted_row])

    with caplog.at_level(logging.INFO, logger="study_backend.routers.v1.queries"):
        result = await query_service.delete_record_from_table(
            table_name="oltp.products",
            record_id=15,
        )

    assert result == deleted_row
    compiled_sql = str(mock_async_connection.execute.await_args.args[0])
    assert "DELETE FROM oltp.products WHERE oltp.products.id = :id_1" in compiled_sql
    assert "RETURNING" in compiled_sql
    mock_async_connection.commit.assert_awaited_once()
    assert "DELETE: deleted id=15 from oltp.products" in caplog.messages


async def test_delete_record_from_table_raises_record_not_found_when_no_row_matched(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
) -> None:
    """Verifies empty ``RETURNING`` rows on delete raise ``RecordNotFoundError``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        make_mock_db_result: Factory fixture for mocked SQLAlchemy results.
    """
    mock_async_connection.execute.return_value = make_mock_db_result(all_rows=[])

    with pytest.raises(
        RecordNotFoundError,
        match="Record with id '404' not found in 'oltp.products'.",
    ):
        await query_service.delete_record_from_table(
            table_name="oltp.products",
            record_id=404,
        )

    mock_async_connection.commit.assert_awaited_once()


async def test_delete_record_from_table_rolls_back_and_raises_conflict_on_integrity_error(
    query_service: QueryService,
    mock_async_connection: MagicMock,
) -> None:
    """Verifies ``IntegrityError`` during delete triggers rollback and ``RecordConflictError``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
    """
    mock_async_connection.execute.side_effect = IntegrityError(
        "DELETE", {}, Exception("referenced by child row")
    )

    with pytest.raises(
        RecordConflictError,
        match="Delete on 'oltp.products' violated a database constraint.",
    ):
        await query_service.delete_record_from_table(
            table_name="oltp.products",
            record_id=1,
        )

    mock_async_connection.rollback.assert_awaited_once()
    mock_async_connection.commit.assert_not_awaited()


@pytest.mark.parametrize(
    "db_error",
    [
        DataError("DELETE", {}, Exception("invalid identifier")),
        StatementError("bad parameter", {}, {}, Exception("bind error")),
    ],
)
async def test_delete_record_from_table_rolls_back_and_raises_invalid_data_error(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    db_error: Exception,
) -> None:
    """Verifies ``DataError`` and ``StatementError`` on delete raise ``InvalidRecordDataError``.

    Args:
        query_service: Service instance under test.
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        db_error: SQLAlchemy data/statement exception raised during execution.
    """
    mock_async_connection.execute.side_effect = db_error

    with pytest.raises(
        InvalidRecordDataError,
        match="Invalid identifier format for 'oltp.products'.",
    ):
        await query_service.delete_record_from_table(
            table_name="oltp.products",
            record_id=1,
        )

    mock_async_connection.rollback.assert_awaited_once()
    mock_async_connection.commit.assert_not_awaited()


async def test_write_operations_invalidate_cache_after_commit(
    query_service: QueryService,
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    make_mock_db_result: Callable[..., MagicMock],
) -> None:
    """Verifies insert, update, and delete invalidate cached keys for the mutated table."""
    cached_key = b"non_auth:study_backend:v1:records:oltp.products:abc"
    mock_redis_client.scan.side_effect = [
        (0, [cached_key]),
        (0, []),
        (0, [cached_key]),
        (0, []),
        (0, [cached_key]),
        (0, []),
    ]
    mock_async_connection.execute.return_value = make_mock_db_result(
        all_rows=[{"id": 10, "name": "Gas"}]
    )

    await query_service.insert_records_into_table(
        table_name="oltp.products",
        records=[{"name": "Gas", "category": "Energy"}],
    )
    await query_service.update_record_in_table(
        table_name="oltp.products",
        record_id=10,
        record={"name": "Natural Gas"},
    )
    await query_service.delete_record_from_table(
        table_name="oltp.products",
        record_id=10,
    )

    assert mock_redis_client.unlink.await_count == 3
