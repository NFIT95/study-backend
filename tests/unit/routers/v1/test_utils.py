"""Module to store unit tests for v1 router validation utilities."""

import logging

import pytest
from fastapi import HTTPException, status

from study_backend.routers.v1 import utils as v1_utils_module
from study_backend.routers.v1.utils import (
    ALLOWED_TABLES,
    check_table_names,
    ensure_created_at_in_select_cols,
)


def test_check_table_names_accepts_all_configured_allowed_tables(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies every configured table in ``ALLOWED_TABLES`` passes without warning.

    Args:
        caplog: Pytest fixture used to capture emitted log records.
    """
    assert len(ALLOWED_TABLES) > 0

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.utils"):
        for table_name in ALLOWED_TABLES:
            check_table_names(table_name)

    assert caplog.records == []


@pytest.mark.parametrize(
    "invalid_table",
    [
        "",
        "products",
        "OLTP.PRODUCTS",
        "oltp.unknown_table",
        "public.users",
    ],
)
def test_check_table_names_raises_404_and_logs_warning_for_disallowed_table(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    invalid_table: str,
) -> None:
    """Verifies disallowed table names raise ``404 Not Found`` and log a warning.

    Args:
        monkeypatch: Pytest fixture used to isolate ``ALLOWED_TABLES``.
        caplog: Pytest fixture used to capture emitted log records.
        invalid_table: Table name not present in ``ALLOWED_TABLES``.
    """
    monkeypatch.setattr(
        v1_utils_module,
        "ALLOWED_TABLES",
        frozenset({"oltp.trades", "oltp.products"}),
    )
    expected_detail = f"Resource not found: '{invalid_table}' is not a valid table."

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.utils"):
        with pytest.raises(HTTPException) as exc_info:
            check_table_names(invalid_table)

    assert exc_info.value.status_code == status.HTTP_404_NOT_FOUND
    assert exc_info.value.detail == expected_detail
    assert expected_detail in caplog.messages


@pytest.mark.parametrize(
    "select_cols",
    [
        ["created_at"],
        ["id", "name", "created_at"],
        ["created_at", "updated_at"],
    ],
)
def test_ensure_created_at_in_select_cols_passes_when_present(
    caplog: pytest.LogCaptureFixture,
    select_cols: list[str],
) -> None:
    """Verifies column lists containing ``created_at`` pass without warning.

    Args:
        caplog: Pytest fixture used to capture emitted log records.
        select_cols: Selected column list containing ``"created_at"``.
    """
    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.utils"):
        ensure_created_at_in_select_cols(select_cols)

    assert caplog.records == []


@pytest.mark.parametrize(
    "select_cols",
    [
        [],
        ["id"],
        ["id", "name", "updated_at"],
        ["CREATED_AT"],
    ],
)
def test_ensure_created_at_in_select_cols_raises_400_and_logs_warning_when_missing(
    caplog: pytest.LogCaptureFixture,
    select_cols: list[str],
) -> None:
    """Verifies column lists omitting ``created_at`` raise ``400 Bad Request`` and log a warning.

    Args:
        caplog: Pytest fixture used to capture emitted log records.
        select_cols: Selected column list missing ``"created_at"``.
    """
    expected_detail = "The 'created_at' column must be included in the select_cols!"

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.utils"):
        with pytest.raises(HTTPException) as exc_info:
            ensure_created_at_in_select_cols(select_cols)

    assert exc_info.value.status_code == status.HTTP_400_BAD_REQUEST
    assert exc_info.value.detail == expected_detail
    assert expected_detail in caplog.messages
