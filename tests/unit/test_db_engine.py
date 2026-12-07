"""Module to store unit tests for the DbEngine lifecycle manager."""

import logging
from unittest.mock import MagicMock

import pytest

from study_backend.database import engine as engine_module
from study_backend.database.engine import DbEngine


@pytest.fixture
def db_engine_instance() -> DbEngine:
    """Provides a fresh, uninitialized ``DbEngine`` instance.

    Returns:
        DbEngine: A new ``DbEngine`` with ``async_db_engine`` set to ``None``.
    """
    return DbEngine()


def test_init_sets_async_db_engine_to_none(db_engine_instance: DbEngine) -> None:
    """Verifies that a newly created ``DbEngine`` has no active engine.

    Args:
        db_engine_instance: Fresh ``DbEngine`` instance under test.
    """
    assert db_engine_instance.async_db_engine is None


def test_initialize_db_async_engine_success(
    db_engine_instance: DbEngine,
    mock_async_engine: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies successful engine initialization with expected pool settings.

    Args:
        db_engine_instance: Fresh ``DbEngine`` instance under test.
        mock_async_engine: Autospec mock returned by ``create_async_engine``.
        monkeypatch: Pytest fixture used to patch settings and engine factory.
        caplog: Pytest fixture used to capture emitted log records.
    """
    fake_url = "postgresql+psycopg://user:pass@localhost:5432/test_db"
    mock_create_engine = MagicMock(return_value=mock_async_engine)
    monkeypatch.setattr(engine_module.settings, "database_url", fake_url)
    monkeypatch.setattr(engine_module, "create_async_engine", mock_create_engine)

    with caplog.at_level(logging.INFO, logger="study_backend.database.engine"):
        db_engine_instance.initialize_db_async_engine()

    assert db_engine_instance.async_db_engine is mock_async_engine
    mock_create_engine.assert_called_once_with(
        fake_url,
        pool_size=10,
        max_overflow=10,
        pool_timeout=30,
        pool_pre_ping=True,
        echo=False,
    )
    assert "Initializing async database engine..." in caplog.messages
    assert "Async database engine initialized successfully." in caplog.messages


@pytest.mark.parametrize("invalid_url", ["", None])
def test_initialize_db_async_engine_raises_when_url_missing(
    db_engine_instance: DbEngine,
    invalid_url: str | None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies ``ValueError`` is raised when ``DATABASE_URL`` is missing.

    Args:
        db_engine_instance: Fresh ``DbEngine`` instance under test.
        invalid_url: Empty string or ``None`` simulating a missing URL setting.
        monkeypatch: Pytest fixture used to patch settings and engine factory.
        caplog: Pytest fixture used to capture emitted log records.
    """
    mock_create_engine = MagicMock()
    monkeypatch.setattr(engine_module.settings, "database_url", invalid_url)
    monkeypatch.setattr(engine_module, "create_async_engine", mock_create_engine)

    with caplog.at_level(logging.ERROR, logger="study_backend.database.engine"):
        with pytest.raises(ValueError, match="DATABASE_URL environment variable is missing!"):
            db_engine_instance.initialize_db_async_engine()

    assert db_engine_instance.async_db_engine is None
    mock_create_engine.assert_not_called()
    assert "DATABASE_URL environment variable is missing!" in caplog.messages


async def test_shut_db_async_engine_down_disposes_initialized_engine(
    db_engine_instance: DbEngine,
    mock_async_engine: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies shutdown disposes an initialized engine and logs progress.

    Args:
        db_engine_instance: Fresh ``DbEngine`` instance under test.
        mock_async_engine: Autospec mock assigned as the active engine.
        caplog: Pytest fixture used to capture emitted log records.
    """
    db_engine_instance.async_db_engine = mock_async_engine

    with caplog.at_level(logging.INFO, logger="study_backend.database.engine"):
        await db_engine_instance.shut_db_async_engine_down()

    mock_async_engine.dispose.assert_awaited_once()
    assert "Disposing async database engine connection pool..." in caplog.messages
    assert "Async database engine disposed successfully." in caplog.messages


async def test_shut_db_async_engine_down_is_noop_when_uninitialized(
    db_engine_instance: DbEngine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies shutdown safely does nothing when no engine is initialized.

    Args:
        db_engine_instance: Fresh ``DbEngine`` instance under test.
        caplog: Pytest fixture used to capture emitted log records.
    """
    with caplog.at_level(logging.INFO, logger="study_backend.database.engine"):
        await db_engine_instance.shut_db_async_engine_down()

    assert db_engine_instance.async_db_engine is None
    assert caplog.messages == []


async def test_shut_db_async_engine_down_propagates_dispose_error(
    db_engine_instance: DbEngine,
    mock_async_engine: MagicMock,
) -> None:
    """Verifies exceptions raised by ``engine.dispose()`` are not swallowed.

    Args:
        db_engine_instance: Fresh ``DbEngine`` instance under test.
        mock_async_engine: Autospec mock configured to raise on ``dispose``.
    """
    mock_async_engine.dispose.side_effect = RuntimeError("Failed to close pool")
    db_engine_instance.async_db_engine = mock_async_engine

    with pytest.raises(RuntimeError, match="Failed to close pool"):
        await db_engine_instance.shut_db_async_engine_down()
