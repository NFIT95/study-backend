"""Module to store async queries for database workloads!"""

import logging
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any

import orjson
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import MetaData, Table, select
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.policies import db_retry_policy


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


class QueryService:
    def __init__(
        self,
        connection: AsyncConnection,
        metadata: MetaData,
        redis_client: Redis,
        logger: logging.Logger | None = None,
    ) -> None:
        """Query the OLTP data model!

        Args:
            connection (AsyncConnection): asynchronous connection to a db.
            metadata (MetaData): SQLAlchemy global metadata registry.
            redis_client (Redis): a client for the Redis cache.
            logger (logging.Logger): a custom logger, defaults to module logger if not passed.
        """
        self.connection: AsyncConnection = connection
        self.metadata: MetaData = metadata
        self.redis_client: Redis = redis_client
        self.logger: logging.Logger = logger if logger is not None else logging.getLogger(__name__)

    @db_retry_policy
    async def get_all_records_from_one_table(
        self,
        table_name: str,
        select_cols: list[str],
        limit: int = 1000,
        cursor: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Get all records from one table!

        Args:
            table_name (str) table to select from the db.
            select_cols (list[str]): lists of cols to select from the table.
            limit (int): max number of records to be returned.
            cursor (datetime | None): timestamp value to filter a db table timestamp column.

        Returns:
            records (list[dict[str, Any]]): a list of records, where each record is a dictionary.
        """
        sorted_cols = ",".join(sorted(select_cols))
        cursor_str = cursor.isoformat() if cursor else "none"
        cache_key = f"query:{table_name}:cols:{sorted_cols}:limit:{limit}:cursor:{cursor_str}"

        try:
            cached_data = await self.redis_client.get(cache_key)
            if cached_data:
                self.logger.info("CACHE HIT: retrieved %s from Redis", table_name)
                return orjson.loads(cached_data)
        except RedisError as e:
            self.logger.warning("Redis cache read failed, falling back to DB: %s", e)
            # not raising as the code now calls postgresql db

        query_metadata_inputs_checker: QueryMetadataInputsChecker = QueryMetadataInputsChecker(
            self.metadata, [table_name], [select_cols]
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()
        table: Table = self.metadata.tables[table_name]

        cols_to_select = [
            table.c[col_to_select].label(f"{table_name}_{col_to_select}")
            for col_to_select in select_cols
        ]

        query = select(*cols_to_select)

        if cursor is not None:
            query = query.where(
                table.c.created_at > cursor
            )  # assumed that every table has a created_at column

        query = query.order_by(table.c.created_at.asc()).limit(limit)

        all_records = await self.connection.execute(query)
        records = [dict(row) for row in all_records.mappings().all()]
        self.logger.info("CACHE MISS: retrieved %s from PostgreSQL", table_name)
        if records:
            try:
                await self.redis_client.setex(
                    name=cache_key, time=300, value=orjson.dumps(records).decode("utf-8")
                )
            except RedisError as e:
                self.logger.warning("Redis cache write failed, ignoring: %s", e)

        return records

    async def get_all_records_from_one_table_stream(
        self, table_name: str, select_cols: list[str], cursor: datetime | None = None
    ) -> AsyncGenerator[dict[str, Any]]:
        """Get all records from one table as a stream of records!

        Args:
            table_name (str): table to select from the db.
            select_cols (list[str]): list of cols to select from the table.
            cursor (datetime | None): timestamp value to resume the stream from a specific point.

        Yields:
            row (dict[str, Any]): a single record as a dictionary.
        """
        query_metadata_inputs_checker: QueryMetadataInputsChecker = QueryMetadataInputsChecker(
            self.metadata, [table_name], [select_cols]
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()
        table: Table = self.metadata.tables[table_name]
        cols_to_select = [
            table.c[col_to_select].label(f"{table_name}_{col_to_select}")
            for col_to_select in select_cols
        ]
        query = select(*cols_to_select)

        if cursor is not None:
            query = query.where(table.c.created_at > cursor)

        query = query.order_by(table.c.created_at.asc())
        all_records = await self.connection.stream(query)
        async for row in all_records.mappings():
            yield dict(row)

        self.logger.info("SUCCESS: retrieved data from %s", table_name)

    # @db_retry_policy
    # async def get_transport_asset_enriched(
    #     self,
    #     select_cols: list[list[str]],
    #     registration_number_filter_values: list[str] | None = None,
    #     created_at_filter_values: list[str] | None = None,
    # ) -> Sequence[RowMapping]:
    #     """Get relevant records from transport asset joined to transport mode!

    #     Args:
    #         select_cols (list[list[str]]): lists of cols to select from the table where each list refers to a table.
    #         registration_number_filter_values (list[str]): values of registration_number to filter for.
    #         created_at_filter_values (list[str]): values of created_at to filter for.

    #     Returns:
    #         records (Sequence[RowMapping]): a list of records, where each record is a dict-like object.
    #     """
    #     cols_to_select: list[Column] = []
    #     table_names: list[str] = ["transport_modes", "transport_assets"]
    #     query_metadata_inputs_checker: QueryMetadataInputsChecker = QueryMetadataInputsChecker(
    #         self.metadata, table_names, select_cols
    #     )
    #     query_metadata_inputs_checker.check_query_metadata_inputs()
    #     transport_modes_table: Table = self.metadata.tables["transport_modes"]
    #     transport_assets_table: Table = self.metadata.tables["transport_assets"]

    #     for table, list_of_select_cols in zip(
    #         [transport_modes_table, transport_assets_table], select_cols
    #     ):
    #         cols_to_select.extend([table.c[col_to_select] for col_to_select in list_of_select_cols])

    #     asset_mode_join = transport_assets_table.join(
    #         transport_modes_table,
    #         transport_assets_table.c.transport_mode_id == transport_modes_table.c.id,
    #     )
    #     query = select(*cols_to_select).select_from(asset_mode_join)

    #     if registration_number_filter_values:
    #         query = query.where(
    #             transport_assets_table.c.registration_number.in_(registration_number_filter_values)
    #         )

    #     if created_at_filter_values:
    #         query = query.where(transport_assets_table.c.created_at.in_(created_at_filter_values))

    #     records = await self.connection.execute(query)
    #     self.logger.info("SUCCESS: retrieved transport asset enriched data")
    #     return records.mappings().all()

    # @db_retry_policy
    # async def get_trades_enriched(
    #     self,
    #     select_cols: list[list[str]],
    #     direction_filter_values: list[str] | None = None,
    #     counterparty_id_filter_values: list[int] | None = None,
    # ) -> Sequence[RowMapping]:
    #     """Get relevant records from trades joined to products and counterparties!

    #     Args:
    #         select_cols (list[list[str]]): lists of cols to select from the table where each list refers to a table.
    #         direction_filter_values (list[str]): values of trade direction to filter for.
    #         counterparty_id_filter_values (list[int]): values of counterparty_id to filter for.

    #     Returns:
    #         records (Sequence[RowMapping]): a list of records, where each record is a dict-like object.
    #     """
    #     cols_to_select: list[Column] = []
    #     table_names: list[str] = ["trades", "products", "counterparties"]
    #     query_metadata_inputs_checker: QueryMetadataInputsChecker = QueryMetadataInputsChecker(
    #         self.metadata, table_names, select_cols
    #     )
    #     query_metadata_inputs_checker.check_query_metadata_inputs()
    #     trades_table: Table = self.metadata.tables["trades"]
    #     products_table: Table = self.metadata.tables["products"]
    #     counterparties_table: Table = self.metadata.tables["counterparties"]

    #     for table, list_of_select_cols in zip(
    #         [trades_table, products_table, counterparties_table], select_cols
    #     ):
    #         cols_to_select.extend([table.c[col_to_select] for col_to_select in list_of_select_cols])

    #     trade_joins = trades_table.join(
    #         products_table,
    #         trades_table.c.product_id == products_table.c.id,
    #     ).join(
    #         counterparties_table,
    #         trades_table.c.counterparty_id == counterparties_table.c.id,
    #     )

    #     query = select(*cols_to_select).select_from(trade_joins)

    #     if direction_filter_values:
    #         query = query.where(trades_table.c.direction.in_(direction_filter_values))

    #     if counterparty_id_filter_values:
    #         query = query.where(trades_table.c.counterparty_id.in_(counterparty_id_filter_values))

    #     records = await self.connection.execute(query)
    #     self.logger.info("SUCCESS: retrieved trades enriched data")
    #     return records.mappings().all()

    # @db_retry_policy
    # async def get_deliveries_enriched(  # pylint: disable=too-many-locals
    #     self,
    #     select_cols: list[list[str]],
    #     status_filter_values: list[str] | None = None,
    #     delivery_date_filter_values: list[str] | None = None,
    # ) -> Sequence[RowMapping]:
    #     """Get relevant records from deliveries joined to trades, locations, and shipments!

    #     Args:
    #         select_cols (list[list[str]]): lists of cols to select from the table where each list refers to a table.
    #         status_filter_values (list[str]): values of delivery status to filter for.
    #         delivery_date_filter_values (list[str]): values of delivery dates to filter for.

    #     Returns:
    #         records (Sequence[RowMapping]): a list of records, where each record is a dict-like object.
    #     """
    #     cols_to_select: list[Column] = []
    #     table_names = ["deliveries", "trades", "locations", "shipments"]
    #     query_metadata_inputs_checker: QueryMetadataInputsChecker = QueryMetadataInputsChecker(
    #         self.metadata, table_names, select_cols
    #     )
    #     query_metadata_inputs_checker.check_query_metadata_inputs()
    #     deliveries_table: Table = self.metadata.tables["deliveries"]
    #     trades_table: Table = self.metadata.tables["trades"]
    #     locations_table: Table = self.metadata.tables["locations"]
    #     shipments_table: Table = self.metadata.tables["shipments"]

    #     for table, list_of_select_cols in zip(
    #         [deliveries_table, trades_table, locations_table, shipments_table], select_cols
    #     ):
    #         cols_to_select.extend([table.c[col_to_select] for col_to_select in list_of_select_cols])

    #     delivery_joins = (
    #         deliveries_table.join(
    #             trades_table,
    #             deliveries_table.c.trade_id == trades_table.c.id,
    #         )
    #         .join(
    #             locations_table,
    #             deliveries_table.c.location_id == locations_table.c.id,
    #         )
    #         .join(
    #             shipments_table,
    #             deliveries_table.c.shipment_id == shipments_table.c.id,
    #         )
    #     )

    #     query = select(*cols_to_select).select_from(delivery_joins)

    #     if status_filter_values:
    #         query = query.where(deliveries_table.c.status.in_(status_filter_values))

    #     if delivery_date_filter_values:
    #         query = query.where(deliveries_table.c.delivery_date.in_(delivery_date_filter_values))

    #     records = await self.connection.execute(query)
    #     self.logger.info("SUCCESS: retrieved deliveries enriched data")
    #     return records.mappings().all()

    # @db_retry_policy
    # async def get_product_enriched(
    #     self,
    #     select_cols: list[list[str]],
    #     ticker_filter_values: list[str] | None = None,
    #     grade_code_filter_values: list[str] | None = None,
    # ) -> Sequence[RowMapping]:
    #     """Get relevant records from products joined to commodities and unit_of_measures!

    #     Args:
    #         select_cols (list[list[str]]): lists of cols to select from the table where each list refers to a table.
    #         ticker_filter_values (list[str] | None): values of ticker to filter for.
    #         grade_code_filter_values (list[str] | None): values of grade_code to filter for.

    #     Returns:
    #         records (Sequence[RowMapping]): a list of records, where each record is a dict-like object.
    #     """
    #     cols_to_select: list[Column] = []
    #     table_names: list[str] = ["products", "commodities", "unit_of_measures"]
    #     query_metadata_inputs_checker: QueryMetadataInputsChecker = QueryMetadataInputsChecker(
    #         self.metadata, table_names, select_cols
    #     )
    #     query_metadata_inputs_checker.check_query_metadata_inputs()
    #     products_table: Table = self.metadata.tables["products"]
    #     commodities_table: Table = self.metadata.tables["commodities"]
    #     uom_table: Table = self.metadata.tables["unit_of_measures"]

    #     for table, list_of_select_cols in zip(
    #         [products_table, commodities_table, uom_table], select_cols
    #     ):
    #         cols_to_select.extend([table.c[col_to_select] for col_to_select in list_of_select_cols])

    #     product_joins = products_table.join(
    #         commodities_table,
    #         products_table.c.commodity_id == commodities_table.c.id,
    #     ).join(
    #         uom_table,
    #         products_table.c.default_unit_id == uom_table.c.id,
    #     )

    #     query = select(*cols_to_select).select_from(product_joins)

    #     if ticker_filter_values:
    #         query = query.where(products_table.c.ticker.in_(ticker_filter_values))

    #     if grade_code_filter_values:
    #         query = query.where(products_table.c.grade_code.in_(grade_code_filter_values))

    #     records = await self.connection.execute(query)
    #     self.logger.info("SUCCESS: retrieved product enriched data")
    #     return records.mappings().all()
