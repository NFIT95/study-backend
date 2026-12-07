"""Module to store auth focused configs!"""

from pwdlib import PasswordHash

AUTH_COLUMNS = ("username", "user_uuid", "hashed_password", "is_active", "created_at")
password_hash: PasswordHash = PasswordHash.recommended()
DUMMY_HASH: str = password_hash.hash("dummypassword")
