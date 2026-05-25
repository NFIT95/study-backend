"""Module to store async queries for oltp workloads!"""

import logging
from collections.abc import Sequence

from sqlalchemy import Column, MetaData, Table, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.oltp_workload.utils import QueryMetadataInputsChecker


class QueryService:
    def __init__(
        self, connection: AsyncConnection, metadata: MetaData, logger: logging.Logger | None = None
    ) -> None:
        """Query the OLTP data model!

        Args:
            connection (AsyncConnection): asynchronous connection to a db.
            metadata (MetaData): SQLAlchemy global metadata registry.
            logger (logging.Logger): a custom logger, defaults to module logger if not passed.
        """
        self.connection: AsyncConnection = connection
        self.metadata: MetaData = metadata
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    async def get_all_records_from_one_table(
        self, table_names: list[str], select_cols: list[list[str]]
    ) -> Sequence[RowMapping]:
        """Get all records from one table!

        Args:
            table_names (list[str]) table to select from the db. A single table name MUST be passed.
            select_cols (list[list[str]]): lists of cols to select from the table. A single set of columns
                MUST be passed.

        Returns:
            all_records (Sequence[RowMapping]): a list of records, where each record is a dict-like object.
        """
        query_metadata_inputs_checker: QueryMetadataInputsChecker = QueryMetadataInputsChecker(
            self.metadata, table_names, select_cols
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()

        table: Table = self.metadata.tables[table_names[0]]

        cols_to_select: list[Column] = [table.c[col_to_select] for col_to_select in select_cols[0]]

        query = select(*cols_to_select)
        all_records = await self.connection.execute(query)
        return all_records.mappings().all()

    async def get_transport_asset_enriched(
        self,
        select_cols: list[list[str]],
        registration_number_filter_values: list[str] | None = None,
        created_at_filter_values: list[str] | None = None,
    ) -> Sequence[RowMapping]:
        """Get relevant records from transport asset joined to transport mode!

        Args:
            select_cols (list[list[str]]): lists of cols to select from the table.
            registration_number_filter_values (list[str]): values of registration_number to filter for.
            created_at_filter_values (list[str]): values of created_at to filter for.

        Returns:
            records (Sequence[RowMapping]): a list of records, where each record is a dict-like object.
        """
        cols_to_select: list[Column] = []

        query_metadata_inputs_checker: QueryMetadataInputsChecker = QueryMetadataInputsChecker(
            self.metadata, ["transport_modes", "transport_assets"], select_cols
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()

        transport_modes_table: Table = self.metadata.tables["transport_modes"]
        transport_assets_table: Table = self.metadata.tables["transport_assets"]

        for table, list_of_select_cols in zip(
            [transport_modes_table, transport_assets_table], select_cols
        ):
            cols_to_select.extend([table.c[col_to_select] for col_to_select in list_of_select_cols])

        asset_mode_join = transport_assets_table.join(
            transport_modes_table,
            transport_assets_table.c.transport_mode_id == transport_modes_table.c.id,
        )

        query = select(*cols_to_select).select_from(asset_mode_join)

        if registration_number_filter_values:
            query = query.where(
                transport_assets_table.c.registration_number.in_(registration_number_filter_values)
            )

        if created_at_filter_values:
            query = query.where(transport_assets_table.c.created_at.in_(created_at_filter_values))

        records = await self.connection.execute(query)
        return records.mappings().all()

    # async def get_product_enriched

    # async def get_trade_enriched

    # async def get_shipment_enriched

    # async def get delivery_enriched
