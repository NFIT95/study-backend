"""Module to store async queries for database workloads!"""

import logging
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any

import orjson
from redis.asyncio import Redis
from sqlalchemy import Column, ColumnElement, MetaData, Table, select
from sqlalchemy.ext.asyncio import AsyncConnection

from study_backend.exceptions import ResourceNotFoundError
from study_backend.policies import db_retry_policy
from study_backend.routers.v1.queries_utils import (
    check_for_redis_cache_hit,
    generate_cache_key,
    get_records_from_result,
    get_select_cols_and_filters,
    set_orjson_dtype_default,
    write_to_redis_cache,
)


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
        """Check whether table_names are in the SQLAlchemy metadata registry.

        Raises:
            ResourceNotFoundError: If a table_name is not in the SQLAlchemy metadata registry.
        """
        for table_name in self.table_names:
            if table_name not in self.metadata.tables:
                available_tables: str = ", ".join(self.metadata.tables.keys())
                error_msg: str = (
                    f"Table '{table_name}' not found. Available tables are {available_tables}"
                )
                raise ResourceNotFoundError(error_msg)

    def check_if_select_cols_are_in_table(self) -> None:
        """Check whether select_cols columns are in table_name table!

        Raises:
            ResourceNotFoundError: If a table_name is not in the SQLAlchemy metadata registry.
        """
        if len(self.table_names) != len(self.select_cols):
            error_msg: str = "table_names and select_cols MUST have the same length!"
            self.logger.error(error_msg)
            raise ResourceNotFoundError(error_msg)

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
                raise ResourceNotFoundError(error_msg)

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
        """Get all records from one table.

        Args:
            table_name (str): Table to select from the database.
            select_cols (list[str]): Columns to select from the table.
            limit (int): Maximum number of records to return.
            cursor (datetime | None): Timestamp cursor to filter created_at.

        Returns:
            list[dict[str, Any]]: Records from the table as plain dictionaries.
        """
        query_metadata_inputs_checker = QueryMetadataInputsChecker(
            self.metadata, [table_name], [select_cols]
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()

        cache_key: str = generate_cache_key(select_cols, limit, cursor, table_name)

        cached_records = await check_for_redis_cache_hit(cache_key, self.redis_client, self.logger)
        if cached_records is not None:
            return cached_records

        table: Table = self.metadata.tables[table_name]
        cols_to_select = [table.c[col_to_select] for col_to_select in select_cols]

        query = select(*cols_to_select)

        if cursor is not None:
            query = query.where(table.c.created_at > cursor)

        query = query.order_by(table.c.created_at.asc()).limit(limit)

        all_records = await self.connection.execute(query)
        records: list[dict[str, Any]] = get_records_from_result(all_records)
        self.logger.info("CACHE MISS: retrieved %s from PostgreSQL", table_name)

        try:
            serialized_records: bytes = orjson.dumps(records, default=set_orjson_dtype_default)
            await write_to_redis_cache(
                serialized_records,
                cache_key,
                self.redis_client,
                self.logger,
            )
        except TypeError as e:
            self.logger.warning("Failed to serialize records for Redis cache: %s", e)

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
        cols_to_select: list[Column] = [table.c[col_to_select] for col_to_select in select_cols]
        query = select(*cols_to_select)

        if cursor is not None:
            query = query.where(table.c.created_at > cursor)

        query = query.order_by(table.c.created_at.asc())
        all_records = await self.connection.stream(query)
        async for row in all_records.mappings():
            yield {str(key): value for key, value in row.items()}

        self.logger.info("SUCCESS: retrieved data from %s", table_name)

    @db_retry_policy
    async def get_trades_enriched(  # pylint: disable=too-many-positional-arguments, too-many-locals
        self,
        trades_to_select_cols: list[str],
        products_to_select_cols: list[str],
        counterparty_to_select_cols: list[str],
        direction_filter_values: list[str] | None = None,
        counterparty_id_filter_values: list[int] | None = None,
        limit: int = 1000,
        cursor: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Get relevant records from trades joined to products and counterparties."""
        table_specs: list[tuple[str, list[str]]] = [
            ("oltp.trades", trades_to_select_cols),
            ("oltp.products", products_to_select_cols),
            ("oltp.counterparties", counterparty_to_select_cols),
        ]
        in_filters: list[tuple[str, str, list[Any] | None]] = [
            ("dir", "direction", direction_filter_values),
            ("cp", "counterparty_id", counterparty_id_filter_values),
        ]

        query_metadata_inputs_checker = QueryMetadataInputsChecker(
            self.metadata,
            [name for name, _ in table_specs],
            [cols for _, cols in table_specs],
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()
        select_cols_and_filters: list[str] = get_select_cols_and_filters(table_specs, in_filters)
        cache_key: str = generate_cache_key(
            select_cols_and_filters,
            limit,
            cursor,
            "oltp.trades_oltp.products_oltp.counterparties",
        )

        cached_records = await check_for_redis_cache_hit(cache_key, self.redis_client, self.logger)
        if cached_records is not None:
            return cached_records

        trades_table: Table = self.metadata.tables["oltp.trades"]
        products_table: Table = self.metadata.tables["oltp.products"]
        counterparties_table: Table = self.metadata.tables["oltp.counterparties"]

        cols_to_select = [
            self.metadata.tables[name].c[col].label(f"{self.metadata.tables[name].name}_{col}")
            for name, cols in table_specs
            for col in cols
        ]

        trade_joins = trades_table.join(
            products_table,
            trades_table.c.product_id == products_table.c.id,
        ).join(
            counterparties_table,
            trades_table.c.counterparty_id == counterparties_table.c.id,
        )

        where_clauses: list[ColumnElement[bool]] = [
            trades_table.c[col_name].in_(values) for _, col_name, values in in_filters if values
        ]
        if cursor is not None:
            where_clauses.append(trades_table.c.created_at > cursor)

        query = (
            select(*cols_to_select)
            .select_from(trade_joins)
            .where(*where_clauses)
            .order_by(trades_table.c.created_at.asc())
            .limit(limit)
        )

        all_records = await self.connection.execute(query)
        records: list[dict[str, Any]] = get_records_from_result(all_records)
        self.logger.info("CACHE MISS: retrieved %s from PostgreSQL", cache_key)

        try:
            serialized_records: bytes = orjson.dumps(records, default=set_orjson_dtype_default)
            await write_to_redis_cache(
                serialized_records, cache_key, self.redis_client, self.logger
            )
        except TypeError as e:
            self.logger.warning("Failed to serialize records for Redis cache: %s", e)

        return records

    @db_retry_policy
    async def get_deliveries_enriched(  # pylint: disable=too-many-positional-arguments, too-many-locals
        self,
        deliveries_to_select_cols: list[str],
        trades_to_select_cols: list[str],
        locations_to_select_cols: list[str],
        shipments_to_select_cols: list[str],
        status_filter_values: list[str] | None = None,
        delivery_date_filter_values: list[str] | None = None,
        limit: int = 1000,
        cursor: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Get relevant records from deliveries joined to trades, locations, and shipments.

        Args:
            deliveries_to_select_cols (list[str]): Columns to select from the deliveries table.
            trades_to_select_cols (list[str]): Columns to select from the trades table.
            locations_to_select_cols (list[str]): Columns to select from the locations table.
            shipments_to_select_cols (list[str]): Columns to select from the shipments table.
            status_filter_values (list[str] | None): Delivery status values to filter by.
            delivery_date_filter_values (list[str] | None): Delivery dates to filter by.
            limit (int): Maximum number of records to return.
            cursor (datetime | None): Timestamp cursor to filter deliveries.created_at.

        Returns:
            list[dict[str, Any]]: Enriched delivery records as plain dictionaries.
        """
        table_specs: list[tuple[str, list[str]]] = [
            ("oltp.deliveries", deliveries_to_select_cols),
            ("oltp.trades", trades_to_select_cols),
            ("oltp.locations", locations_to_select_cols),
            ("oltp.shipments", shipments_to_select_cols),
        ]
        in_filters: list[tuple[str, str, list[Any] | None]] = [
            ("status", "status", status_filter_values),
            ("date", "delivery_date", delivery_date_filter_values),
        ]

        query_metadata_inputs_checker = QueryMetadataInputsChecker(
            self.metadata,
            [name for name, _ in table_specs],
            [cols for _, cols in table_specs],
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()
        select_cols_and_filters: list[str] = get_select_cols_and_filters(table_specs, in_filters)
        cache_key: str = generate_cache_key(
            select_cols_and_filters,
            limit,
            cursor,
            "oltp.deliveries_oltp.trades_oltp.locations_oltp.shipments",
        )

        cached_records = await check_for_redis_cache_hit(cache_key, self.redis_client, self.logger)
        if cached_records is not None:
            return cached_records

        deliveries_table: Table = self.metadata.tables["oltp.deliveries"]
        trades_table: Table = self.metadata.tables["oltp.trades"]
        locations_table: Table = self.metadata.tables["oltp.locations"]
        shipments_table: Table = self.metadata.tables["oltp.shipments"]

        cols_to_select = [
            self.metadata.tables[name].c[col].label(f"{self.metadata.tables[name].name}_{col}")
            for name, cols in table_specs
            for col in cols
        ]

        delivery_joins = (
            deliveries_table.join(
                trades_table,
                deliveries_table.c.trade_id == trades_table.c.id,
            )
            .join(
                locations_table,
                deliveries_table.c.location_id == locations_table.c.id,
            )
            .join(
                shipments_table,
                deliveries_table.c.shipment_id == shipments_table.c.id,
            )
        )

        where_clauses: list[ColumnElement[bool]] = [
            deliveries_table.c[col_name].in_(values) for _, col_name, values in in_filters if values
        ]
        if cursor is not None:
            where_clauses.append(deliveries_table.c.created_at > cursor)

        query = (
            select(*cols_to_select)
            .select_from(delivery_joins)
            .where(*where_clauses)
            .order_by(deliveries_table.c.created_at.asc())
            .limit(limit)
        )

        all_records = await self.connection.execute(query)
        records: list[dict[str, Any]] = get_records_from_result(all_records)
        self.logger.info("CACHE MISS: retrieved %s from PostgreSQL", cache_key)

        try:
            serialized_records: bytes = orjson.dumps(records, default=set_orjson_dtype_default)
            await write_to_redis_cache(
                serialized_records, cache_key, self.redis_client, self.logger
            )
        except TypeError as e:
            self.logger.warning("Failed to serialize records for Redis cache: %s", e)

        return records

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
