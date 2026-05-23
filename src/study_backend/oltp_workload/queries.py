"""Module to store async queries for oltp workloads!"""

import logging
from collections.abc import Sequence

from sqlalchemy import Column, MetaData, Table, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.oltp_workload.utils import QueryInputsChecker


class QueryService:
    def __init__(self, metadata: MetaData, logger: logging.Logger | None = None) -> None:
        """Query the OLTP data model!

        Args:
            logger (logging.Logger) = a custom logger, defaults to module logger if not passed.
        """
        self.metadata: MetaData = metadata
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    async def get_all_records_from_one_table(
        self, connection: AsyncConnection, table_name: str, select_cols: list[str]
    ) -> Sequence[RowMapping]:
        """Get all records from one table!

        Args:
            connection (AsyncConnection): an async connection to a db.
            table_name (str): table to select from the db.
            select_cols (list[str]): cols to select from the table.

        Returns:
            all_records (Sequence[RowMapping]): a list of records, where each record is a dict-like object.
        """

        query_inputs_checker: QueryInputsChecker = QueryInputsChecker(
            self.metadata,
            table_name,
            select_cols,
        )
        query_inputs_checker.check_inputs()

        table: Table = self.metadata.tables[table_name]

        cols_to_select: list[Column] = [table.c[select_col] for select_col in select_cols]

        query = select(*cols_to_select)
        result = await connection.execute(query)
        return result.mappings().all()

    async def implement_this_method(self) -> None:
        pass
