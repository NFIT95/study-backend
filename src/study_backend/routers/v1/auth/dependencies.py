"""Module to store auth focused dependencies!"""

import logging
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from study_backend.configs import auth_settings
from study_backend.database.queries import QueryService
from study_backend.dependencies import get_query_service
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


# TO DO: this should be worked on further with the correct table in the DB
async def get_current_active_user(
    token_data: Annotated[TokenData, Depends(get_current_user_token)],  # noqa: ARG001
    service: Annotated[QueryService, Depends(get_query_service)],
) -> dict[str, Any]:  # In the future, type-hint this to your User model!
    """Fetches the user from the DB and ensures they are not disabled."""

    # Assuming you have a method to get a single record by username
    records = await service.get_all_records_from_one_table(
        table_name="users",
        select_cols=["id", "username", "disabled"],
        # Add logic in your QueryService to filter by username!
    )

    # Example logic: if user is not found or disabled
    if not records:
        raise HTTPException(status_code=401, detail="User not found")

    user = dict(records[0])

    if user.get("disabled", False):
        raise HTTPException(status_code=400, detail="Inactive user")

    return user
