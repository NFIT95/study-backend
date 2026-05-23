"""Module to store utils for oltp workloads!"""

import logging
from typing import Any

from sqlalchemy import MetaData, Table


class QueryInputsChecker:
    def __init__(
        self,
        metadata: MetaData,
        table_name: Any,
        select_cols: Any,
        logger: logging.Logger | None = None,
    ) -> None:
        """Check query inputs!

        Args:
            metadata (MetaData): SQLAlchemy global metadata registry.
            table_name (Any): name of the table to query.
            select_cols (Any): cols to select from the table.
            logger (logging.Logger) = a customer logger, defaults to module logger if not passed.
        """
        self.metadata: MetaData = metadata
        self.table_name: Any = table_name
        self.select_cols: Any = select_cols
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    def check_table_name(self) -> None:
        """Check whether table_name is a valid input!

        Raises:
            ValueError: if table_name is not a valid input.
        """
        if not isinstance(self.table_name, str):
            error_msg: str = f"table_name must be a string, got {type(self.table_name)} instead."
            raise ValueError(error_msg)

        if self.table_name not in self.metadata.tables:
            available_tables: str = ", ".join(self.metadata.tables.keys())
            error_msg: str = (
                f"Table {self.table_name} not found. Available tables are {available_tables}"
            )
            raise ValueError(error_msg)

    def check_select_cols(self) -> None:
        """Check whether select_cols is a valid input!

        Raises:
            ValueError: if select_cols is not a valid input.
        """
        table: Table = self.metadata.tables[self.table_name]

        if not isinstance(self.select_cols, list):
            error_msg: str = f"select_cols must be a list, got {type(self.select_cols)} instead."
            raise ValueError(error_msg)

        if not self.select_cols:
            error_msg: str = "Please pass a select_cols!"
            raise ValueError(error_msg)

        non_strings: list[Any] = [col for col in self.select_cols if not isinstance(col, str)]
        if non_strings:
            error_msg: str = f"All items in select_cols must be strings. Found invalid types: {[type(item) for item in non_strings]}"
            raise ValueError(error_msg)

        invalid_cols: list[str] = [col for col in self.select_cols if col not in table.c]
        if invalid_cols:
            error_msg: str = f"These columns are invalid {', '.join(invalid_cols)}"
            raise ValueError(error_msg)

    def check_inputs(self):
        self.check_table_name()
        self.check_select_cols()
