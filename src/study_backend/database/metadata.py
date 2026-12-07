"""Mdoule to store shared SQLAlchemy MetaData instance with naming conventions."""

from sqlalchemy import MetaData

SQL_ALCHEMY_NAMING_CONVENTIONS: dict[str, str] = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

metadata: MetaData = MetaData(naming_convention=SQL_ALCHEMY_NAMING_CONVENTIONS)
