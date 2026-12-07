"""Module to store auth focused pydantic models!"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class Token(BaseModel):
    """Standard OAuth2 token response schema."""

    access_token: str
    token_type: str


class TokenData(BaseModel):
    """Payload extracted from the JWT token."""

    user_uuid: UUID


class UserInDB(BaseModel):
    """Internal representation of a user record in the database."""

    user_uuid: UUID
    username: str
    hashed_password: str
    is_active: bool
    created_at: datetime


class UserRecord(BaseModel):
    """Public representation of a user record."""

    user_uuid: UUID
    username: str
    is_active: bool
    created_at: datetime
