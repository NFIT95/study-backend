"""Unit tests for v1 authentication router endpoints."""

import logging
from collections.abc import Callable
from datetime import timedelta
from unittest.mock import MagicMock
from uuid import UUID

import pytest
from fastapi import HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from study_backend.routers.v1.auth import router as auth_router_module
from study_backend.routers.v1.auth.dependencies import UserRecord
from study_backend.routers.v1.auth.queries import UserInDB
from study_backend.routers.v1.auth.router import (
    Token,
    login_for_access_token,
    read_current_user,
)


async def test_login_for_access_token_success(
    make_request: Callable[..., Request],
    make_user_in_db: Callable[..., UserInDB],
    mock_auth_service: MagicMock,
    sample_user_uuid: UUID,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies valid credentials return a bearer token with no-cache headers.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
        mock_auth_service: Autospec ``AuthQueryService`` mock.
        sample_user_uuid: Deterministic UUID assigned to the test user.
        monkeypatch: Pytest fixture used to stub password verification and JWT creation.
    """
    user = make_user_in_db(
        user_uuid=sample_user_uuid,
        username="alice",
        hashed_password="$argon2id$stored-hash",
        is_active=True,
    )
    mock_auth_service.get_user_by_username.return_value = user
    mock_verify = MagicMock(return_value=True)
    mock_create_token = MagicMock(return_value="signed.jwt.token")
    monkeypatch.setattr(auth_router_module, "verify_password", mock_verify)
    monkeypatch.setattr(auth_router_module, "create_access_token", mock_create_token)

    request = make_request(method="POST", path="/v1/auth/login")
    response = Response()
    form_data = OAuth2PasswordRequestForm(username="alice", password="correct-password")

    result = await login_for_access_token(
        request=request,
        response=response,
        form_data=form_data,
        auth_service=mock_auth_service,
    )

    assert result == Token(access_token="signed.jwt.token", token_type="bearer")
    mock_auth_service.get_user_by_username.assert_awaited_once_with(username="alice")
    mock_verify.assert_called_once_with("correct-password", "$argon2id$stored-hash")
    mock_create_token.assert_called_once_with(
        data={"sub": str(sample_user_uuid)},
        expires_delta=timedelta(minutes=60),
    )
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Pragma"] == "no-cache"


async def test_login_for_access_token_unknown_user_verifies_dummy_hash_and_raises_401(
    make_request: Callable[..., Request],
    mock_auth_service: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies unknown usernames run ``DUMMY_HASH`` verification, log a warning, and raise 401.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        mock_auth_service: Autospec ``AuthQueryService`` mock returning ``None``.
        monkeypatch: Pytest fixture used to spy on password verification and JWT creation.
        caplog: Pytest fixture used to capture emitted log records.
    """
    mock_auth_service.get_user_by_username.return_value = None
    mock_verify = MagicMock(return_value=False)
    mock_create_token = MagicMock()
    monkeypatch.setattr(auth_router_module, "verify_password", mock_verify)
    monkeypatch.setattr(auth_router_module, "create_access_token", mock_create_token)

    request = make_request(method="POST", path="/v1/auth/login")
    response = Response()
    form_data = OAuth2PasswordRequestForm(username="ghost", password="some-password")

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.router"):
        with pytest.raises(HTTPException) as exc_info:
            await login_for_access_token(
                request=request,
                response=response,
                form_data=form_data,
                auth_service=mock_auth_service,
            )

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.detail == "Incorrect username or password"
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}
    mock_verify.assert_called_once_with("some-password", auth_router_module.DUMMY_HASH)
    mock_create_token.assert_not_called()
    assert "Cache-Control" not in response.headers
    assert "Pragma" not in response.headers
    assert "Login failed: invalid credentials for username 'ghost'." in caplog.messages


async def test_login_for_access_token_wrong_password_raises_401(
    make_request: Callable[..., Request],
    make_user_in_db: Callable[..., UserInDB],
    mock_auth_service: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies an invalid password logs a warning and raises ``401 Unauthorized``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_in_db: Factory fixture for building ``UserInDB`` instances.
        mock_auth_service: Autospec ``AuthQueryService`` mock.
        monkeypatch: Pytest fixture used to stub password verification and JWT creation.
        caplog: Pytest fixture used to capture emitted log records.
    """
    user = make_user_in_db(username="alice", hashed_password="$argon2id$stored-hash")
    mock_auth_service.get_user_by_username.return_value = user
    mock_verify = MagicMock(return_value=False)
    mock_create_token = MagicMock()
    monkeypatch.setattr(auth_router_module, "verify_password", mock_verify)
    monkeypatch.setattr(auth_router_module, "create_access_token", mock_create_token)

    request = make_request(method="POST", path="/v1/auth/login")
    response = Response()
    form_data = OAuth2PasswordRequestForm(username="alice", password="wrong-password")

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.router"):
        with pytest.raises(HTTPException) as exc_info:
            await login_for_access_token(
                request=request,
                response=response,
                form_data=form_data,
                auth_service=mock_auth_service,
            )

    assert exc_info.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert exc_info.value.detail == "Incorrect username or password"
    assert exc_info.value.headers == {"WWW-Authenticate": "Bearer"}
    mock_verify.assert_called_once_with("wrong-password", "$argon2id$stored-hash")
    mock_create_token.assert_not_called()
    assert "Login failed: invalid credentials for username 'alice'." in caplog.messages


async def test_login_for_access_token_inactive_user_raises_403(
    make_request: Callable[..., Request],
    make_user_in_db: Callable[..., UserInDB],
    mock_auth_service: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verifies a disabled account logs a warning and raises ``403 Forbidden``.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_in_db: Factory fixture for building an inactive ``UserInDB``.
        mock_auth_service: Autospec ``AuthQueryService`` mock.
        monkeypatch: Pytest fixture used to stub password verification and JWT creation.
        caplog: Pytest fixture used to capture emitted log records.
    """
    inactive_user = make_user_in_db(username="disabled_user", is_active=False)
    mock_auth_service.get_user_by_username.return_value = inactive_user
    mock_verify = MagicMock(return_value=True)
    mock_create_token = MagicMock()
    monkeypatch.setattr(auth_router_module, "verify_password", mock_verify)
    monkeypatch.setattr(auth_router_module, "create_access_token", mock_create_token)

    request = make_request(method="POST", path="/v1/auth/login")
    response = Response()
    form_data = OAuth2PasswordRequestForm(username="disabled_user", password="correct-password")

    with caplog.at_level(logging.WARNING, logger="study_backend.routers.v1.auth.router"):
        with pytest.raises(HTTPException) as exc_info:
            await login_for_access_token(
                request=request,
                response=response,
                form_data=form_data,
                auth_service=mock_auth_service,
            )

    assert exc_info.value.status_code == status.HTTP_403_FORBIDDEN
    assert exc_info.value.detail == "Inactive user"
    mock_create_token.assert_not_called()
    assert "Cache-Control" not in response.headers
    assert "Pragma" not in response.headers
    assert "Login failed: inactive user account 'disabled_user'." in caplog.messages


async def test_read_current_user_returns_user_and_sets_private_no_store_header(
    make_request: Callable[..., Request],
    make_user_record: Callable[..., UserRecord],
) -> None:
    """Verifies ``/me`` returns the authenticated user with private no-store caching.

    Args:
        make_request: Factory fixture for building ASGI ``Request`` instances.
        make_user_record: Factory fixture for building ``UserRecord`` instances.
    """
    current_user = make_user_record(username="alice")
    request = make_request(method="GET", path="/v1/auth/me")
    response = Response()

    result = await read_current_user(
        request=request,
        response=response,
        current_user=current_user,
    )

    assert result is current_user
    assert response.headers["Cache-Control"] == "private, no-store"
