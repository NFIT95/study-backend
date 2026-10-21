"""Module to store auth focused utils!"""

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from study_backend.configs import auth_settings
from study_backend.routers.v1.auth.configs import DUMMY_HASH, password_hash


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
