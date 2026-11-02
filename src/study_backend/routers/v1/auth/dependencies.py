"""Module to store auth focused dependencies!"""

import logging
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.configs import auth_settings, metadata
from study_backend.dependencies import get_db_connection, get_redis_client
from study_backend.routers.v1.auth.queries import AuthQueryService
from study_backend.routers.v1.auth.schemas import TokenData

module_logger: logging.Logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/v1/auth/login")


async def get_current_user_token(
    token: Annotated[str, Depends(oauth2_scheme)],
) -> TokenData:
    """Decodes the JWT and validates its structural integrity."""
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
        )
        username: str | None = payload.get("sub")
        if username is None:
            module_logger.warning("Token validation failed: Missing 'sub' claim.")
            raise credentials_exception

        return TokenData(username=username)

    except jwt.ExpiredSignatureError as e:
        module_logger.info("Token validation failed: Token has expired.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        ) from e
    except jwt.InvalidTokenError as e:
        module_logger.warning("Token validation failed: Invalid signature.")
        raise credentials_exception from e


async def get_auth_query_service(
    redis_client: Redis = Depends(get_redis_client),
    connection: AsyncConnection = Depends(get_db_connection),
) -> AuthQueryService:
    """Injects the database and redis connections into the AuthQueryService."""
    return AuthQueryService(connection=connection, redis_client=redis_client, metadata=metadata)


async def get_current_active_user(
    token_data: Annotated[TokenData, Depends(get_current_user_token)],
    auth_service: Annotated[AuthQueryService, Depends(get_auth_query_service)],
) -> dict[str, Any]:
    """
    Fetches the current user based on the decoded JWT and verifies their account is active!

    Args:
        token_data (TokenData): The validated JWT payload containing the username.
        auth_service (AuthQueryService): Injected service for auth-specific DB operations.

    Raises:
        HTTPException (401): If the username in the token no longer exists in the database.
        HTTPException (400): If the user's account is marked as disabled (inactive).

    Returns:
        dict[str, Any]: The user record retrieved from the database or cache.
    """
    user = await auth_service.get_user_by_username(username=token_data.username)

    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")

    if user.get("users_is_active", False):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Inactive user")

    return user
