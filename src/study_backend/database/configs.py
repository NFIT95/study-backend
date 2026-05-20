"""Module to store local configs for the postgresql database!"""

import os

DATABASE_URL: str | None = os.getenv("DATABASE_URL")
