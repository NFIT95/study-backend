"""Module to store auth focused utils!"""

import hashlib
import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt

from study_backend.routers.v1.auth.configs import DUMMY_HASH, password_hash
from study_backend.settings import auth_settings

logger = logging.getLogger(__name__)


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    """Verifies a plaintext password against a stored hash while mitigating timing attacks.

    Performs a dummy hash verification when ``hashed_password`` is ``None`` so
    execution time remains constant regardless of whether the user exists.

    Args:
        plain_password: The raw plaintext password supplied during
            authentication.
        hashed_password: The stored password hash, or ``None`` if no matching
            user record was found.

    Returns:
        ``True`` if ``hashed_password`` is provided and matches
        ``plain_password``; ``False`` otherwise.
    """
    if hashed_password is None:
        password_hash.verify(plain_password, DUMMY_HASH)
        return False
    return password_hash.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Generates a secure cryptographic hash of a plaintext password.

    Args:
        password: The raw plaintext password to hash.

    Returns:
        str: The hashed password string formatted for database storage.
    """
    return password_hash.hash(password)


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """Generates a signed JSON Web Token (JWT) with an expiration claim.

    Copies the input payload, adds an ``exp`` timestamp in UTC, and signs the
    token using the configured JWT secret key and algorithm.

    Args:
        data: Claims dictionary to encode into the JWT payload.
        expires_delta: Optional duration until token expiration. Defaults to
            15 minutes if not provided.

    Returns:
        str: The encoded and signed JWT string.
    """
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(UTC) + expires_delta
    else:
        expire = datetime.now(UTC) + timedelta(minutes=15)

    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(
        to_encode, auth_settings.jwt_secret_key, algorithm=auth_settings.jwt_algorithm
    )
    return encoded_jwt


def generate_cache_key(filter_col: str, value: str | UUID) -> str:
    """Generate a unique cache key for the query based on selected columns, limit, cursor, and table name.

    Args:
        filter_col: The column to filter by.
        value: The value to filter by.

    Returns:
        str: A unique cache key for the query.
    """
    fingerprint: str = f"{filter_col}:{value}"
    query_hash: str = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:16]
    cache_key: str = f"auth:study_backend:v1:auth:users:{query_hash}"
    return cache_key
