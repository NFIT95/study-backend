"""Module to store Authentication router and API endpoints!"""

import asyncio
import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from study_backend.dependencies import limiter
from study_backend.routers.v1.auth.configs import DUMMY_HASH
from study_backend.routers.v1.auth.dependencies import (
    get_auth_query_service,
    get_current_active_user,
)
from study_backend.routers.v1.auth.queries import AuthQueryService
from study_backend.routers.v1.auth.schemas import Token, UserRecord
from study_backend.routers.v1.auth.utils import create_access_token, verify_password

router = APIRouter(tags=["Authentication"])

logger = logging.getLogger(__name__)


@router.post(
    "/login",
    response_model=Token,
    status_code=status.HTTP_200_OK,
    summary="Login to get an access token",
    operation_id="login_for_access_token",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Incorrect username or password."},
        status.HTTP_403_FORBIDDEN: {"description": "Inactive user account."},
    },
)
@limiter.limit("5/minute")
async def login_for_access_token(
    request: Request,  # noqa: ARG001
    response: Response,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    auth_service: Annotated[AuthQueryService, Depends(get_auth_query_service)],
) -> Token:
    """Authenticates a user and returns a JWT access token.

    Verifies the submitted credentials against the stored password hash using
    constant-time verification, checks that the account is active, sets
    non-caching response headers, and issues a 60-minute bearer JWT.

    Args:
        request: Incoming HTTP request, required by the rate limiter.
        response: FastAPI response object used to set ``Cache-Control`` and
            ``Pragma`` headers.
        form_data: OAuth2 password form containing the username and password.
        auth_service: Injected service used to look up authentication user
            records.

    Returns:
        A ``Token`` instance containing the signed JWT access token and
        ``"bearer"`` token type.

    Raises:
        HTTPException: With status ``401 Unauthorized`` if the username or
            password is invalid, or status ``403 Forbidden`` if the user
            account is inactive.
    """
    user_record = await auth_service.get_user_by_username(username=form_data.username)

    hashed_password = user_record.hashed_password if user_record else DUMMY_HASH
    is_password_valid = await asyncio.to_thread(
        verify_password, form_data.password, hashed_password
    )
    if not user_record or not is_password_valid:
        logger.warning("Login failed: invalid credentials for username '%s'.", form_data.username)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user_record.is_active:
        logger.warning("Login failed: inactive user account '%s'.", form_data.username)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Inactive user")

    access_token = create_access_token(
        data={"sub": str(user_record.user_uuid)}, expires_delta=timedelta(minutes=60)
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"

    return Token(access_token=access_token, token_type="bearer")  # nosec B106


@router.get(
    "/me",
    response_model=UserRecord,
    status_code=status.HTTP_200_OK,
    summary="Get current authenticated user",
    operation_id="get_current_user",
    responses={
        status.HTTP_401_UNAUTHORIZED: {"description": "Invalid or expired token."},
        status.HTTP_403_FORBIDDEN: {"description": "User account is inactive."},
    },
)
@limiter.limit("60/minute")
async def read_current_user(
    request: Request,  # noqa: ARG001
    response: Response,
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],
) -> UserRecord:
    """Returns the profile of the currently authenticated user.

    Sets the ``Cache-Control`` response header to ``private, no-store`` to
    prevent caching of user profile data.

    Args:
        request: Incoming HTTP request, required by the rate limiter.
        response: FastAPI response object used to set the ``Cache-Control``
            header.
        current_user: Authenticated active user resolved by
            ``get_current_active_user``.

    Returns:
        The ``UserRecord`` for the currently authenticated user.
    """
    response.headers["Cache-Control"] = "private, no-store"
    return current_user
