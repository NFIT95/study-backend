"""Module to store auth focused dependencies!"""

import logging
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.database.registry import metadata
from study_backend.dependencies import get_auth_redis_cache_client, get_db_connection
from study_backend.routers.v1.auth.queries import AuthQueryService
from study_backend.routers.v1.auth.schemas import TokenData, UserRecord
from study_backend.settings import auth_settings

logger: logging.Logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/v1/auth/login")


async def get_current_user_token(
    token: Annotated[str, Depends(oauth2_scheme)],
) -> TokenData:
    """Decodes a JWT bearer token and validates its structural integrity.

    Verifies the token signature, expiration, and required claims (``exp`` and
    ``sub``), then parses the subject claim into a ``UUID``.

    Args:
        token: Bearer JWT extracted from the ``Authorization`` header via
            ``oauth2_scheme``.

    Returns:
        TokenData: A ``TokenData`` instance containing the authenticated user's ``UUID``.

    Raises:
        HTTPException: With status ``401 Unauthorized`` if the token has
            expired, fails signature or claim validation, or contains an
            invalid ``sub`` UUID.
    """
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            auth_settings.jwt_secret_key,
            algorithms=[auth_settings.jwt_algorithm],
            options={"require": ["exp", "sub"]},
        )
        sub = payload.get("sub")
        if not isinstance(sub, str):
            raise credentials_exception
        return TokenData(user_uuid=UUID(sub))

    except jwt.ExpiredSignatureError as e:
        logger.info("Token validation failed: Token has expired.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from e
    except (jwt.InvalidTokenError, ValueError) as e:
        logger.warning("Token validation failed: %s", type(e).__name__)
        raise credentials_exception from e


async def get_auth_query_service(
    connection: Annotated[AsyncConnection, Depends(get_db_connection)],
    auth_redis_cache_client: Annotated[Redis, Depends(get_auth_redis_cache_client)],
) -> AuthQueryService:
    """Provides an ``AuthQueryService`` instance with injected dependencies.

    Args:
        connection: Active asynchronous SQLAlchemy database connection
            provided by ``get_db_connection``.
        auth_redis_cache_client: Redis client used for authentication caching,
            provided by ``get_auth_redis_cache_client``.

    Returns:
        An ``AuthQueryService`` instance configured with the database
        connection, Redis client, and SQLAlchemy ``metadata``.
    """
    return AuthQueryService(
        connection=connection, redis_client=auth_redis_cache_client, metadata=metadata
    )


async def get_current_active_user(
    token_data: Annotated[TokenData, Depends(get_current_user_token)],
    auth_service: Annotated[AuthQueryService, Depends(get_auth_query_service)],
) -> UserRecord:
    """
    Fetches the current user based on the decoded JWT and verifies their account is active!

    Args:
        token_data: The validated JWT payload containing the user_uuid.
        auth_service: Injected service for auth-specific DB operations.

    Raises:
        HTTPException (401): If the user_uuid in the token no longer exists in the database.
        HTTPException (403): If the user's account is marked as disabled (inactive).

    Returns:
        UserRecord: The user record retrieved from the database or cache.
    """
    user_in_db = await auth_service.get_user_by_uuid(user_uuid=token_data.user_uuid)

    if not user_in_db:
        logger.warning("Auth failed: user_uuid %s not found.", token_data.user_uuid)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user_in_db.is_active:
        logger.warning("Auth failed: user_uuid %s is inactive.", token_data.user_uuid)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")

    return UserRecord(
        user_uuid=user_in_db.user_uuid,
        username=user_in_db.username,
        is_active=user_in_db.is_active,
        created_at=user_in_db.created_at,
    )
