"""Module to store integration tests for authentication rejection paths and security headers."""

from datetime import timedelta
from uuid import uuid4

import httpx
import pytest

from study_backend.routers.v1.auth.utils import create_access_token

pytestmark = pytest.mark.integration


async def test_login_rejects_wrong_password_and_unknown_user(
    app_client: httpx.AsyncClient,
    seeded_active_user: tuple[str, str],
) -> None:
    """Verify bad credentials and unknown usernames return HTTP 401 with Bearer challenge.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        seeded_active_user: Active user ``(username, password)`` credentials.
    """
    active_username, _ = seeded_active_user

    bad_password_resp = await app_client.post(
        "/v1/auth/login",
        data={"username": active_username, "password": "DefinitelyWrongPassword!"},
    )
    assert bad_password_resp.status_code == 401
    assert bad_password_resp.headers.get("www-authenticate") == "Bearer"

    unknown_user_resp = await app_client.post(
        "/v1/auth/login",
        data={"username": "nonexistent@studybackend.dev", "password": "AnyPassword123!"},
    )
    assert unknown_user_resp.status_code == 401
    assert unknown_user_resp.headers.get("www-authenticate") == "Bearer"


async def test_login_rejects_inactive_user_with_403(
    app_client: httpx.AsyncClient,
    seeded_inactive_user: tuple[str, str],
) -> None:
    """Verify a seeded inactive user with valid password receives HTTP 403 Forbidden.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        seeded_inactive_user: Inactive user ``(username, password)`` credentials.
    """
    inactive_username, inactive_password = seeded_inactive_user
    resp = await app_client.post(
        "/v1/auth/login",
        data={"username": inactive_username, "password": inactive_password},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == "Inactive user"


async def test_protected_endpoints_reject_missing_tampered_and_expired_tokens(
    app_client: httpx.AsyncClient,
) -> None:
    """Verify missing, malformed, and expired JWTs are rejected with HTTP 401.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
    """
    missing_resp = await app_client.get("/v1/auth/me")
    assert missing_resp.status_code == 401

    tampered_resp = await app_client.get(
        "/v1/get_records/oltp.commodities",
        headers={"Authorization": "Bearer not.a.valid.jwt"},
        params={"select_cols": ["id", "created_at"]},
    )
    assert tampered_resp.status_code == 401

    expired_token = create_access_token(
        data={"sub": str(uuid4())},
        expires_delta=timedelta(minutes=-5),
    )
    expired_resp = await app_client.get(
        "/v1/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert expired_resp.status_code == 401


async def test_auth_endpoints_set_no_store_cache_headers(
    app_client: httpx.AsyncClient,
    seeded_active_user: tuple[str, str],
) -> None:
    """Verify ``/v1/auth/login`` and ``/v1/auth/me`` emit strict Cache-Control headers.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        seeded_active_user: Active user ``(username, password)`` credentials.
    """
    username, password = seeded_active_user

    login_resp = await app_client.post(
        "/v1/auth/login",
        data={"username": username, "password": password},
    )
    assert login_resp.status_code == 200
    assert login_resp.headers.get("cache-control") == "no-store"
    assert login_resp.headers.get("pragma") == "no-cache"

    token = login_resp.json()["access_token"]
    me_resp = await app_client.get(
        "/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.headers.get("cache-control") == "private, no-store"
