"""Module to store the authentication router and endpoints!"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm

from study_backend.routers.v1.auth.dependencies import get_auth_query_service
from study_backend.routers.v1.auth.queries import AuthQueryService
from study_backend.routers.v1.auth.schemas import Token
from study_backend.routers.v1.auth.utils import create_access_token, verify_password

router = APIRouter(tags=["Authentication"])


@router.post(
    "/login",
    response_model=Token,
    status_code=status.HTTP_200_OK,
    summary="Login to get an access token",
    operation_id="login_for_access_token",
)
async def login_for_access_token(
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    auth_service: Annotated[AuthQueryService, Depends(get_auth_query_service)],
) -> Token:
    """Authenticates a user and returns a JWT access token!"""
    user = await auth_service.get_user_by_username(username=form_data.username)

    hashed_password = user.get("users_hashed_password") if user else None
    if not user or not verify_password(form_data.password, hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.get("users_is_active", True):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Inactive user")

    access_token = create_access_token(data={"sub": user["users_username"]})

    return Token(access_token=access_token, token_type="bearer")  # nosec B106
