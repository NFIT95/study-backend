"""Module to store unit tests for v1 authentication utility functions."""

import hashlib
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import UUID

import jwt
import pytest

from study_backend.routers.v1.auth import utils as auth_utils_module
from study_backend.routers.v1.auth.utils import (
    create_access_token,
    generate_cache_key,
    get_password_hash,
    verify_password,
)

TEST_JWT_SECRET = "test-jwt-secret-key-at-least-32-bytes-long!"
TEST_JWT_ALGORITHM = "HS256"


@pytest.fixture(autouse=True)
def patch_auth_jwt_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patches JWT secret and algorithm settings for isolated token tests.

    Args:
        monkeypatch: Pytest fixture used to override ``auth_settings`` fields.
    """
    monkeypatch.setattr(auth_utils_module.auth_settings, "jwt_secret_key", TEST_JWT_SECRET)
    monkeypatch.setattr(auth_utils_module.auth_settings, "jwt_algorithm", TEST_JWT_ALGORITHM)


def test_get_password_hash_returns_salted_non_plaintext_hash() -> None:
    """Verifies password hashing hides plaintext and uses unique salts."""
    plain = "S3cur3P@ssword!"

    hash_one = get_password_hash(plain)
    hash_two = get_password_hash(plain)

    assert isinstance(hash_one, str)
    assert hash_one != plain
    assert hash_one != hash_two


def test_verify_password_matches_valid_and_rejects_invalid_password() -> None:
    """Verifies real hash round-trip returns ``True`` only for matching passwords."""
    plain = "S3cur3P@ssword!"
    hashed = get_password_hash(plain)

    assert verify_password(plain, hashed) is True
    assert verify_password("WrongPassword!", hashed) is False


def test_verify_password_runs_dummy_hash_and_returns_false_when_hash_is_none(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verifies ``None`` hash still invokes ``DUMMY_HASH`` to mitigate timing attacks.

    Args:
        monkeypatch: Pytest fixture used to replace ``password_hash.verify``.
    """
    mock_verify = MagicMock(return_value=True)
    monkeypatch.setattr(auth_utils_module.password_hash, "verify", mock_verify)

    result = verify_password("any-password", None)

    assert result is False
    mock_verify.assert_called_once_with("any-password", auth_utils_module.DUMMY_HASH)


def test_create_access_token_uses_default_15_minute_expiration(
    sample_user_uuid: UUID,
) -> None:
    """Verifies default token expiration is 15 minutes and input dict is not mutated.

    Args:
        sample_user_uuid: Deterministic UUID encoded into the ``sub`` claim.
    """
    original_data = {"sub": str(sample_user_uuid), "role": "user"}
    data_snapshot = original_data.copy()

    before = datetime.now(UTC) + timedelta(minutes=15)
    token = create_access_token(data=original_data)
    after = datetime.now(UTC) + timedelta(minutes=15)

    assert original_data == data_snapshot
    assert "exp" not in original_data

    decoded = jwt.decode(token, TEST_JWT_SECRET, algorithms=[TEST_JWT_ALGORITHM])
    assert decoded["sub"] == str(sample_user_uuid)
    assert decoded["role"] == "user"
    assert int(before.timestamp()) <= decoded["exp"] <= int(after.timestamp()) + 1


def test_create_access_token_uses_custom_expires_delta(
    sample_user_uuid: UUID,
) -> None:
    """Verifies a custom ``expires_delta`` controls the JWT ``exp`` claim.

    Args:
        sample_user_uuid: Deterministic UUID encoded into the ``sub`` claim.
    """
    custom_delta = timedelta(hours=2)
    before = datetime.now(UTC) + custom_delta
    token = create_access_token(
        data={"sub": str(sample_user_uuid)},
        expires_delta=custom_delta,
    )
    after = datetime.now(UTC) + custom_delta

    decoded = jwt.decode(token, TEST_JWT_SECRET, algorithms=[TEST_JWT_ALGORITHM])
    assert decoded["sub"] == str(sample_user_uuid)
    assert int(before.timestamp()) <= decoded["exp"] <= int(after.timestamp()) + 1


def test_generate_cache_key_matches_expected_format_and_sha256_prefix() -> None:
    """Verifies the cache key prefix and 16-char SHA-256 fingerprint calculation."""
    expected_hash = hashlib.sha256(b"username:alice").hexdigest()[:16]

    key = generate_cache_key("username", "alice")

    assert key == f"auth:study_backend:v1:auth:users:{expected_hash}"


def test_generate_cache_key_handles_uuid_identically_to_string(
    sample_user_uuid: UUID,
) -> None:
    """Verifies ``UUID`` and its string representation produce the same cache key.

    Args:
        sample_user_uuid: Deterministic UUID used as the filter value.
    """
    key_from_uuid = generate_cache_key("user_uuid", sample_user_uuid)
    key_from_str = generate_cache_key("user_uuid", str(sample_user_uuid))

    assert key_from_uuid == key_from_str


def test_generate_cache_key_differs_across_columns_and_values() -> None:
    """Verifies distinct filter columns or values produce distinct cache keys."""
    key_username_alice = generate_cache_key("username", "alice")
    key_username_bob = generate_cache_key("username", "bob")
    key_email_alice = generate_cache_key("email", "alice")

    assert len({key_username_alice, key_username_bob, key_email_alice}) == 3
