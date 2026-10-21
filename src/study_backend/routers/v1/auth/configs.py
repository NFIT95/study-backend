"""Module to store auth focused configs!"""

from pwdlib import PasswordHash

password_hash: PasswordHash = PasswordHash.recommended()
DUMMY_HASH: str = password_hash.hash("dummypassword")
