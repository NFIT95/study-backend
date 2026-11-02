"""Module to store auth focused pydantic models!"""

from pydantic import BaseModel


class Token(BaseModel):
    """Standard OAuth2 token response schema."""

    access_token: str
    token_type: str


class TokenData(BaseModel):
    """Payload extracted from the JWT token."""

    username: str
