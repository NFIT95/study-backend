"""Unit tests for v1 query helper, pagination, and Redis cache utilities."""

import hashlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock

import orjson
import pytest
from redis.exceptions import RedisError

from study_backend.routers.v1.configs import (
    ENRICHED_DELIVERIES_CACHE_TABLE,
    ENRICHED_TRADES_CACHE_TABLE,
)
from study_backend.routers.v1.queries_utils import (
    check_for_redis_cache_hit,
    generate_cache_key,
    get_paginated_response_data,
    get_records_from_result,
    get_select_cols_and_filters,
    invalidate_table_cache,
    set_orjson_dtype_default,
    write_to_redis_cache,
)


def test_get_select_cols_and_filters_formats_columns_only() -> None:
    """Verifies table-column pairs flatten into ``table:column`` tokens in order."""
    result = get_select_cols_and_filters(
        table_specs=[
            ("trades", ["id", "price"]),
            ("counterparties", ["name"]),
        ]
    )

    assert result == ["trades:id", "trades:price", "counterparties:name"]


def test_get_select_cols_and_filters_includes_non_empty_in_filters_and_skips_empty() -> None:
    """Verifies non-empty ``IN`` filters append tokens while ``None`` and empty lists skip."""
    result = get_select_cols_and_filters(
        table_specs=[("trades", ["id"])],
        in_filters=[
            ("status", "status", ["OPEN", "SETTLED"]),
            ("empty_list", "region", []),
            ("none_filter", "desk", None),
            ("currency", "ccy", ("USD",)),
        ],
    )

    assert result == [
        "trades:id",
        "status:OPEN",
        "status:SETTLED",
        "currency:USD",
    ]


def test_get_select_cols_and_filters_returns_empty_list_when_given_no_inputs() -> None:
    """Verifies empty ``table_specs`` and default ``in_filters`` return an empty list."""
    assert get_select_cols_and_filters(table_specs=[]) == []


def test_generate_cache_key_matches_expected_sha256_format_without_cursor() -> None:
    """Verifies cache key prefix, column sorting, and SHA-256 fingerprint for ``None`` cursor."""
    expected_fingerprint = "a:1,b:2|50|none"
    expected_hash = hashlib.sha256(expected_fingerprint.encode("utf-8")).hexdigest()[:16]

    key = generate_cache_key(
        select_cols_and_filters=["b:2", "a:1"],
        limit=50,
        cursor=None,
        table_name="trades",
    )

    assert key == f"non_auth:study_backend:v1:records:trades:{expected_hash}"


def test_generate_cache_key_is_order_independent_for_cols_and_filters() -> None:
    """Verifies input ordering of ``select_cols_and_filters`` does not alter the key."""
    cursor = datetime(2026, 3, 10, 14, 0, 0, tzinfo=UTC)

    key_one = generate_cache_key(["trades:id", "status:OPEN", "trades:price"], 25, cursor, "trades")
    key_two = generate_cache_key(["status:OPEN", "trades:price", "trades:id"], 25, cursor, "trades")

    assert key_one == key_two


def test_generate_cache_key_normalizes_naive_and_offset_datetimes_to_utc() -> None:
    """Verifies naive and timezone-offset cursors normalize to identical UTC keys."""
    utc_cursor = datetime(2026, 3, 10, 12, 0, 0, tzinfo=UTC)
    naive_cursor = datetime(2026, 3, 10, 12, 0, 0, tzinfo=UTC)
    offset_cursor = datetime(2026, 3, 10, 14, 0, 0, tzinfo=timezone(timedelta(hours=2)))

    key_utc = generate_cache_key(["trades:id"], 10, utc_cursor, "trades")
    key_naive = generate_cache_key(["trades:id"], 10, naive_cursor, "trades")
    key_offset = generate_cache_key(["trades:id"], 10, offset_cursor, "trades")

    assert key_utc == key_naive == key_offset


def test_generate_cache_key_differs_across_limit_cursor_and_table() -> None:
    """Verifies changing ``limit``, ``cursor``, or ``table_name`` produces distinct keys."""
    t1 = datetime(2026, 3, 10, 12, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 3, 10, 12, 5, 0, tzinfo=UTC)

    base = generate_cache_key(["trades:id"], 10, t1, "trades")
    diff_limit = generate_cache_key(["trades:id"], 20, t1, "trades")
    diff_cursor = generate_cache_key(["trades:id"], 10, t2, "trades")
    diff_table = generate_cache_key(["trades:id"], 10, t1, "deliveries")

    assert len({base, diff_limit, diff_cursor, diff_table}) == 4


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("123.45"), "123.45"),
        (Decimal(0), "0"),
        (Decimal("-99.950"), "-99.950"),
    ],
)
def test_set_orjson_dtype_default_serializes_decimal(
    value: Decimal,
    expected: str,
) -> None:
    """Verifies ``Decimal`` values convert to their string representation for ``orjson``.

    Args:
        value: ``Decimal`` instance passed to ``set_orjson_dtype_default``.
        expected: Expected string output.
    """
    assert set_orjson_dtype_default(value) == expected
    serialized = orjson.dumps({"amount": value}, default=set_orjson_dtype_default)
    assert serialized == f'{{"amount":"{expected}"}}'.encode()


def test_set_orjson_dtype_default_raises_type_error_for_unsupported_type() -> None:
    """Verifies unsupported objects raise ``TypeError``."""
    with pytest.raises(TypeError, match="is not JSON serializable"):
        set_orjson_dtype_default({1, 2, 3})


def test_get_paginated_response_data_has_next_page_with_datetime_cursor() -> None:
    """Verifies ``limit + 1`` records slice to ``limit`` and format ``datetime`` cursor."""
    t1 = datetime(2026, 1, 1, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 1, 1, 10, 1, 0, tzinfo=UTC)
    t3 = datetime(2026, 1, 1, 10, 2, 0, tzinfo=UTC)
    records = [
        {"id": 1, "created_at": t1},
        {"id": 2, "created_at": t2},
        {"id": 3, "created_at": t3},
    ]

    payload = get_paginated_response_data(records=records, limit=2)

    assert payload == {
        "data": [
            {"id": 1, "created_at": t1},
            {"id": 2, "created_at": t2},
        ],
        "metadata": {
            "limit": 2,
            "next_cursor": t2.isoformat(),
        },
    }
    assert len(records) == 3


def test_get_paginated_response_data_supports_custom_non_datetime_cursor_column() -> None:
    """Verifies non-``datetime`` cursor columns pass through without ``.isoformat()``."""
    records = [
        {"seq_id": 101},
        {"seq_id": 102},
        {"seq_id": 103},
    ]

    payload = get_paginated_response_data(records=records, limit=2, cursor_column_name="seq_id")

    assert payload == {
        "data": [{"seq_id": 101}, {"seq_id": 102}],
        "metadata": {"limit": 2, "next_cursor": 102},
    }


async def test_invalidate_table_cache_scans_and_unlinks_table_and_enriched_keys(
    mock_redis_client: MagicMock,
) -> None:
    """Verifies mutating a joined table invalidates both direct and enriched caches."""
    key_direct_1 = b"non_auth:study_backend:v1:records:oltp.products:aaa"
    key_direct_2 = b"non_auth:study_backend:v1:records:oltp.products:bbb"
    key_enriched = f"non_auth:study_backend:v1:records:{ENRICHED_TRADES_CACHE_TABLE}:ccc".encode()
    mock_redis_client.scan.side_effect = [
        (42, [key_direct_1]),
        (0, [key_direct_2]),
        (0, [key_enriched]),
    ]

    await invalidate_table_cache("oltp.products", mock_redis_client)

    assert mock_redis_client.scan.await_count == 3
    scan_patterns = [call.kwargs["match"] for call in mock_redis_client.scan.await_args_list]
    assert scan_patterns == [
        "non_auth:study_backend:v1:records:oltp.products:*",
        "non_auth:study_backend:v1:records:oltp.products:*",
        f"non_auth:study_backend:v1:records:{ENRICHED_TRADES_CACHE_TABLE}:*",
    ]
    assert mock_redis_client.unlink.await_count == 3
    mock_redis_client.unlink.assert_any_await(key_direct_1)
    mock_redis_client.unlink.assert_any_await(key_direct_2)
    mock_redis_client.unlink.assert_any_await(key_enriched)


async def test_invalidate_table_cache_trades_invalidates_both_enriched_views(
    mock_redis_client: MagicMock,
) -> None:
    """Verifies mutating ``oltp.trades`` scans direct, enriched trades, and enriched deliveries."""
    mock_redis_client.scan.return_value = (0, [])

    await invalidate_table_cache("oltp.trades", mock_redis_client)

    scan_patterns = [call.kwargs["match"] for call in mock_redis_client.scan.await_args_list]
    assert scan_patterns == [
        "non_auth:study_backend:v1:records:oltp.trades:*",
        f"non_auth:study_backend:v1:records:{ENRICHED_TRADES_CACHE_TABLE}:*",
        f"non_auth:study_backend:v1:records:{ENRICHED_DELIVERIES_CACHE_TABLE}:*",
    ]
    mock_redis_client.unlink.assert_not_awaited()


async def test_invalidate_table_cache_swallows_redis_error(
    mock_redis_client: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies Redis errors during invalidation are logged and do not raise."""
    mock_redis_client.scan.side_effect = RedisError("connection lost")

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.queries_utils"):
        await invalidate_table_cache("oltp.units_of_measure", mock_redis_client)

    assert any("Redis cache invalidation failed" in msg for msg in caplog.messages)
