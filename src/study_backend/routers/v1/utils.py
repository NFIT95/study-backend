"""Module to store utils for API endpoints!"""

from fastapi import HTTPException, status

from study_backend.routers.v1.configs import ALLOWED_TABLES
from study_backend.routers.v1.queries import QueryService


def check_table_names(table_name: str, service: QueryService) -> None:
    """Check if the provided table name is in the list of allowed tables.

    Args:
        table_name (str): The name of the table to check.
        service (QueryService): The query service instance.

    Raises:
        HTTPException: If the table name is not in the list of allowed tables.
    """
    if table_name not in ALLOWED_TABLES:
        error_msg: str = f"Resource not found: '{table_name}' is not a valid table."
        service.logger.warning(error_msg)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=error_msg)


def ensure_created_at_in_select_cols(select_cols: list[str], service: QueryService) -> None:
    """Ensure that 'created_at' is included in the list of selected columns.

    Args:
        select_cols (list[str]): The list of columns to select from the table.
        service (QueryService): The query service instance.

    Raises:
        HTTPException: If 'created_at' is not included in the list of selected columns.
    """
    if "created_at" not in select_cols:
        error_msg: str = "The 'created_at' column must be included in the select_cols!"
        service.logger.warning(error_msg)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_msg)
