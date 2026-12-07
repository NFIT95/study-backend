"""Module to store the authentication router and endpoints!"""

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
    """Authenticates a user and returns a JWT access token!"""
    user_record = await auth_service.get_user_by_username(username=form_data.username)

    hashed_password = user_record.hashed_password if user_record else DUMMY_HASH
    is_password_valid = await asyncio.to_thread(
        verify_password, form_data.password, hashed_password
    )
    if not user_record or not is_password_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user_record.is_active:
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
    """Returns the profile of the currently authenticated user."""
    response.headers["Cache-Control"] = "private, no-store"
    return current_user
