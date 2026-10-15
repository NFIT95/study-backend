"""Module to store core models for database workloads!"""

from sqlalchemy import MetaData

from study_backend.configs import SQL_ALCHEMY_NAMING_CONVENTIONS

metadata: MetaData = MetaData(naming_convention=SQL_ALCHEMY_NAMING_CONVENTIONS)
