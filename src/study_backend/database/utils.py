"""Module to store utils for oltp workloads!"""

import logging

from sqlalchemy import MetaData, Table


class QueryMetadataInputsChecker:
    """Class to check for query SQLAlchemy metadata registry related inputs!"""

    def __init__(
        self,
        metadata: MetaData,
        table_names: list[str],
        select_cols: list[list[str]],
        logger: logging.Logger | None = None,
    ) -> None:
        """Check SQLAlchemy metadata registry related inputs!

        Args:
            metadata (MetaData): SQLAlchemy global metadata registry.
            table_names (list[str]): names of the tables to query.
            select_cols (list[list[str]]): table names and cols to be selected from those tables.
            logger (logging.Logger) = a custom logger, defaults to module logger if not passed.
        """
        self.metadata: MetaData = metadata
        self.table_names: list[str] = table_names
        self.select_cols: list[list[str]] = select_cols
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    def check_if_tables_are_in_metadata(self) -> None:
        """Check whether table_names are in the SQLAlchemy metadata registry!

        Raises:
            ValueError: if a table_name is not in SQLAlchemy metadata registry.
        """
        for table_name in self.table_names:
            if table_name not in self.metadata.tables:
                available_tables: str = ", ".join(self.metadata.tables.keys())
                error_msg: str = (
                    f"Table '{table_name}' not found. Available tables are {available_tables}"
                )
                self.logger.error(error_msg)
                raise ValueError(error_msg)

    def check_if_select_cols_are_in_table(self) -> None:
        """Check whether select_cols columns are in table_name table!

        Raises:
            ValueError: if a column is not in table_name table.
        """
        if len(self.table_names) != len(self.select_cols):
            error_msg: str = "table_names and select_cols MUST have the same length!"
            self.logger.error(error_msg)
            raise ValueError(error_msg)

        for table_name, select_cols_list in zip(self.table_names, self.select_cols):
            table: Table = self.metadata.tables[table_name]

            invalid_cols: list[str] = [
                select_col for select_col in select_cols_list if select_col not in table.c
            ]

            if invalid_cols:
                error_msg: str = (
                    f"Invalid columns requested for table '{table_name}': {', '.join(invalid_cols)}"
                )
                self.logger.error(error_msg)
                raise ValueError(error_msg)

    def check_query_metadata_inputs(self) -> None:
        """Check query metadata inputs!"""
        self.check_if_tables_are_in_metadata()
        self.check_if_select_cols_are_in_table()
