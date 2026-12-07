"""Module to store unit tests for v1 authentication FastAPI dependencies."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from fastapi import HTTPException, status

from study_backend.routers.v1.auth import dependencies as auth_deps_module
from study_backend.routers.v1.auth.dependencies import (
    TokenData,
    UserRecord,
    get_auth_query_service,
    get_current_active_user,
    get_current_user_token,
)

TEST_JWT_SECRET = "test-jwt-secret-key-at-least-32-bytes-long!"
TEST_JWT_ALGORITHM = "HS256"


@pytest.fixture(autouse=True)
def patch_auth_jwt_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patches JWT secret and algorithm settings for isolated token tests.

    Args:
        monkeypatch: Pytest fixture used to override ``auth_settings`` fields.
    """
    monkeypatch.setattr(auth_deps_module.auth_settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(auth_deps_module.auth_settings, "jwt_algorithm", TEST_JWT_ALGORITHM)


async def test_get_current_user_token_valid_jwt(
    sample_user_uuid: UUID,
    make_jwt_token: Callable[..., str],
) -> None:
    """Verifies a valid JWT decodes into ``TokenData`` with the expected UUID.

    Args:
        sample_user_uuid: Deterministic UUID encoded into the ``sub`` claim.
        make_jwt_token: Factory fixture for encoding signed JWTs.
    """
    token = make_jwt_token(
        {
            "sub": str(sample_user_uuid),
            "exp": datetime.now(UTC) + timedelta(minutes=15),
        }
    )

    result = await get_current_user_token(token=token)

    assert result == TokenData(user_uuid=sample_user_uuid)


async def test_get_current_user_token_raises_401_on_expired_token(
    sample_user_uuid: UUID,
    make_jwt_token: Callable[..., str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies an expired JWT raises 401 with an expiration detail and info log.

    Args:
        sample_user_uuid: Deterministic UUID encoded into the ``sub`` claim.
        make_jwt_token: Factory fixture for encoding signed JWTs.
        caplog: Pytest fixture used to capture emitted log records.
    """
    expired_token = make_jwt_token(
        {
            "sub": str(sample_user_uuid),
            "exp": datetime.now(UTC) - timedelta(seconds=10),
        }
    )

    with caplog.at_level(logging.INFO, logger="study_backend.routers.v1.auth.dependencies"):
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user_token(token=expired_token)

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.detail == "Token has expired"
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}
    assert "Token validation failed: Token has expired." in caplog.messages


async def test_get_current_user_token_raises_401_on_invalid_signature(
    sample_user_uuid: UUID,
    make_jwt_token: Callable[..., str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a JWT signed with the wrong secret raises 401 and logs a warning.

    Args:
        sample_user_uuid: Deterministic UUID encoded into the ``sub`` claim.
        make_jwt_token: Factory fixture for encoding signed JWTs.
        caplog: Pytest fixture used to capture emitted log records.
    """
    bad_sig_token = make_jwt_token(
        {
            "sub": str(sample_user_uuid),
            "exp": datetime.now(UTC) + timedelta(minutes=15),
        },
        secret_key="a-completely-different-secret-key-32-bytes!",
    )

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.dependencies"):
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user_token(token=bad_sig_token)

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.detail == "Could not validate credentials"
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}
    assert "Token validation failed: InvalidSignatureError" in caplog.messages


@pytest.mark.parametrize(
    ("payload", "expected_error_name"),
    [
        ({"sub": "11111111-2222-3333-4444-555555555555"}, "MissingRequiredClaimError"),
        ({"exp": datetime.now(UTC) + timedelta(minutes=15)}, "MissingRequiredClaimError"),
        (
            {"sub": "not-a-valid-uuid", "exp": datetime.now(UTC) + timedelta(minutes=15)},
            "ValueError",
        ),
    ],
)
async def test_get_current_user_token_raises_401_on_invalid_claims(
    make_jwt_token: Callable[..., str],
    caplog: pytest.LogCaptureFixture,
    payload: dict[str, object],
    expected_error_name: str,
) -> None:
    """Verifies missing required claims or malformed ``sub`` UUIDs raise 401.

    Args:
        make_jwt_token: Factory fixture for encoding signed JWTs.
        caplog: Pytest fixture used to capture emitted log records.
        payload: JWT claims dictionary missing required fields or with a bad UUID.
        expected_error_name: Expected exception class name logged as a warning.
    """
    token = make_jwt_token(payload)

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.dependencies"):
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user_token(token=token)

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.detail == "Could not validate credentials"
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}
    assert f"Token validation failed: {expected_error_name}" in caplog.messages


async def test_get_current_user_token_raises_401_on_malformed_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a syntactically invalid JWT string raises 401 and logs a warning.

    Args:
        caplog: Pytest fixture used to capture emitted log records.
    """
    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.dependencies"):
        with pytest.raises(HTTPException) as exc_info:
            await get_current_user_token(token="not.a.valid.jwt")

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.detail == "Could not validate credentials"
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}
    assert "Token validation failed: DecodeError" in caplog.messages


async def test_get_current_user_token_raises_401_when_sub_is_not_string(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies a non-string ``sub`` claim triggers the credentials exception.

    Args:
        monkeypatch: Pytest fixture used to stub ``jwt.decode`` output.
    """
    monkeypatch.setattr(
        auth_deps_module.jwt,
        "decode",
        MagicMock(return_value={"sub": 12345, "exp": 9999999999}),
    )

    with pytest.raises(HTTPException) as exc_info:
        await get_current_user_token(token="stubbed-token")

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.detail == "Could not validate credentials"
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}


async def test_get_auth_query_service_wires_dependencies(
    mock_async_connection: MagicMock,
    mock_redis_client: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies ``get_auth_query_service`` constructs the service with injected deps.

    Args:
        mock_async_connection: Autospec ``AsyncConnection`` mock.
        mock_redis_client: Autospec ``Redis`` client mock.
        monkeypatch: Pytest fixture used to spy on ``AuthQueryService``.
    """
    mock_service_instance = MagicMock()
    mock_service_cls = MagicMock(return_value=mock_service_instance)
    monkeypatch.setattr(auth_deps_module, "AuthQueryService", mock_service_cls)

    service = await get_auth_query_service(
        connection=mock_async_connection,
        auth_redis_cache_client=mock_redis_client,
    )

    assert service is mock_service_instance
    mock_service_cls.assert_called_once_with(
        connection=mock_async_connection,
        redis_client=mock_redis_client,
        metadata=auth_deps_module.metadata,
    )


async def test_get_current_active_user_returns_user_record(
    sample_user_uuid: UUID,
    make_user_record: Callable[..., UserRecord],
    mock_auth_service: MagicMock,
) -> None:
    """Verifies an active user lookup returns a populated ``UserRecord``.

    Args:
        sample_user_uuid: Deterministic UUID passed via ``TokenData``.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
        mock_auth_service: Autospec ``AuthQueryService`` mock.
    """
    expected_user = make_user_record(user_uuid=sample_user_uuid, is_active=True)
    mock_auth_service.get_user_by_uuid.return_value = expected_user
    token_data = TokenData(user_uuid=sample_user_uuid)

    result = await get_current_active_user(
        token_data=token_data,
        auth_service=mock_auth_service,
    )

    assert result == expected_user
    mock_auth_service.get_user_by_uuid.assert_awaited_once_with(user_uuid=sample_user_uuid)


async def test_get_current_active_user_raises_401_when_user_not_found(
    sample_user_uuid: UUID,
    mock_auth_service: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a missing user in the database logs a warning and raises ``401 Unauthorized``.

    Args:
        sample_user_uuid: Deterministic UUID passed via ``TokenData``.
        mock_auth_service: Autospec ``AuthQueryService`` mock returning ``None``.
        caplog: Pytest fixture used to capture emitted log records.
    """
    mock_auth_service.get_user_by_uuid.return_value = None
    token_data = TokenData(user_uuid=sample_user_uuid)

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.dependencies"):
        with pytest.raises(HTTPException) as exc_info:
            await get_current_active_user(
                token_data=token_data,
                auth_service=mock_auth_service,
            )

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.detail == "Could not validate credentials"
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}
    mock_auth_service.get_user_by_uuid.assert_awaited_once_with(user_uuid=sample_user_uuid)
    assert f"Auth failed: user_uuid {sample_user_uuid} not found." in caplog.messages


async def test_get_current_active_user_raises_403_when_user_inactive(
    sample_user_uuid: UUID,
    make_user_record: Callable[..., UserRecord],
    mock_auth_service: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a disabled user account logs a warning and raises ``403 Forbidden``.

    Args:
        sample_user_uuid: Deterministic UUID passed via ``TokenData``.
        make_user_record: Factory fixture for building an inactive ``UserRecord``.
        mock_auth_service: Autospec ``AuthQueryService`` mock.
        caplog: Pytest fixture used to capture emitted log records.
    """
    inactive_user = make_user_record(user_uuid=sample_user_uuid, is_active=False)
    mock_auth_service.get_user_by_uuid.return_value = inactive_user
    token_data = TokenData(user_uuid=sample_user_uuid)

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.dependencies"):
        with pytest.raises(HTTPException) as exc_info:
            await get_current_active_user(
                token_data=token_data,
                auth_service=mock_auth_service,
            )

    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert exc_info.value.detail == "Inactive user"
    mock_auth_service.get_user_by_uuid.assert_awaited_once_with(user_uuid=sample_user_uuid)
    assert f"Auth failed: user_uuid {sample_user_uuid} is inactive." in caplog.messages
