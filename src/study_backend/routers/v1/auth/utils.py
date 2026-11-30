"""Module to store auth focused utils!"""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt

from study_backend.routers.v1.auth.configs import DUMMY_HASH, password_hash
from study_backend.settings import auth_settings


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    """Verifies a password, neutralizing timing attacks if the user doesn't exist."""
    if hashed_password is None:
        password_hash.verify(plain_password, DUMMY_HASH)
        return False
    return password_hash.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    """Hashes a password for database storage."""
    return password_hash.hash(password)


def create_access_token(data: dict[str, Any], expires_delta: timedelta | None = None) -> str:
    """Generates a signed JWT token."""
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
        select_cols (list[str]): The list of columns to select from the table.
        limit (int): The maximum number of records to retrieve.
        cursor (datetime | None): The cursor for pagination, if any.
        table_name (str): The name of the database table.

    Returns:
        str: A unique cache key for the query.
    """
    fingerprint: str = f"{filter_col}:{value}"
    query_hash: str = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()[:16]
    cache_key: str = f"auth:study_backend:v1:auth:users:{query_hash}"
    return cache_key
