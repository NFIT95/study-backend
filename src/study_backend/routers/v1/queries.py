"""Module to store asynchronous database query and mutation services for v1 endpoints!"""

import logging
from collections.abc import AsyncGenerator
from datetime import datetime
from typing import Any

import orjson
from redis.asyncio import Redis
from sqlalchemy import Column, ColumnElement, MetaData, Table, delete, insert, select, update
from sqlalchemy.exc import DataError, IntegrityError, StatementError
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import functions

from study_backend.exceptions import (
    InvalidRecordDataError,
    RecordConflictError,
    RecordNotFoundError,
    ResourceNotFoundError,
)
from study_backend.policies import db_retry_policy
from study_backend.routers.v1.configs import (
    ENRICHED_DELIVERIES_CACHE_TABLE,
    ENRICHED_TRADES_CACHE_TABLE,
)
from study_backend.routers.v1.queries_utils import (
    check_for_redis_cache_hit,
    generate_cache_key,
    get_records_from_result,
    get_select_cols_and_filters,
    invalidate_table_cache,
    set_orjson_dtype_default,
    write_to_redis_cache,
)

logger = logging.getLogger(__name__)


class QueryMetadataInputsChecker:
    """Validates table and column names against a SQLAlchemy ``MetaData`` registry.

    Attributes:
        metadata: SQLAlchemy ``MetaData`` registry containing table definitions.
        table_names: List of table names to validate.
        select_cols: List of column-name lists corresponding to each entry in
            ``table_names``.
    """

    def __init__(
        self,
        metadata: MetaData,
        table_names: list[str],
        select_cols: list[list[str]],
    ) -> None:
        """Initializes the ``QueryMetadataInputsChecker``.

        Args:
            metadata: SQLAlchemy global ``MetaData`` registry.
            table_names: Names of the tables to validate.
            select_cols: Column-name lists corresponding to each table in
                ``table_names``.
        """
        self.metadata: MetaData = metadata
        self.table_names: list[str] = table_names
        self.select_cols: list[list[str]] = select_cols

    def check_if_tables_are_in_metadata(self) -> None:
        """Checks whether all ``table_names`` exist in ``metadata``.

        Raises:
            ResourceNotFoundError: If any table name is not found in the
                SQLAlchemy ``MetaData`` registry.
        """
        for table_name in self.table_names:
            if table_name not in self.metadata.tables:
                available_tables: str = ", ".join(self.metadata.tables.keys())
                error_msg: str = (
                    f"Table '{table_name}' not found. Available tables are {available_tables}"
                )
                raise ResourceNotFoundError(error_msg)

    def check_if_select_cols_are_in_table(self) -> None:
        """Checks whether all requested columns exist on their target tables.

        Raises:
            ResourceNotFoundError: If ``table_names`` and ``select_cols`` have
                different lengths, or if any column in ``select_cols`` does not
                exist in its corresponding table.
        """
        if len(self.table_names) != len(self.select_cols):
            error_msg: str = "table_names and select_cols MUST have the same length!"
            logger.error(error_msg)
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
                logger.error(error_msg)
                raise ResourceNotFoundError(error_msg)

    def check_query_metadata_inputs(self) -> None:
        """Validates that all requested tables and columns exist in metadata.

        Raises:
            ResourceNotFoundError: If a requested table or column does not exist
                in ``metadata``, or if ``table_names`` and ``select_cols``
                differ in length.
        """
        self.check_if_tables_are_in_metadata()
        self.check_if_select_cols_are_in_table()


class QueryService:
    """Handles read-through cached queries and mutations for the OLTP data model.

    Attributes:
        connection: Active asynchronous SQLAlchemy database connection.
        metadata: SQLAlchemy ``MetaData`` registry containing table definitions.
        redis_client: Redis client used for query result caching and invalidation.
    """

    def __init__(
        self,
        connection: AsyncConnection,
        metadata: MetaData,
        redis_client: Redis,
    ) -> None:
        """Initializes the ``QueryService``.

        Args:
            connection: Asynchronous SQLAlchemy database connection.
            metadata: SQLAlchemy global ``MetaData`` registry.
            redis_client: Redis client used for caching query results.
        """
        self.connection: AsyncConnection = connection
        self.metadata: MetaData = metadata
        self.redis_client: Redis = redis_client

    @db_retry_policy
    async def get_all_records_from_one_table(
        self,
        table_name: str,
        select_cols: list[str],
        limit: int = 1000,
        cursor: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Fetches records from a single table using a read-through Redis cache.

        Validates the table and column names against metadata, checks Redis for
        a cached result, and falls back to querying PostgreSQL ordered ascending
        by ``created_at``.

        Args:
            table_name: Name of the database table to query.
            select_cols: Column names to select from the table.
            limit: Maximum number of records to return. Defaults to 1000.
            cursor: Optional ``created_at`` timestamp cursor; when provided,
                only records created strictly after this timestamp are returned.

        Returns:
            A list of dictionaries representing the selected table rows.

        Raises:
            ResourceNotFoundError: If ``table_name`` or any column in
                ``select_cols`` does not exist in ``metadata``.
        """
        query_metadata_inputs_checker = QueryMetadataInputsChecker(
            self.metadata, [table_name], [select_cols]
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()

        cache_key: str = generate_cache_key(select_cols, limit, cursor, table_name)

        cached_records = await check_for_redis_cache_hit(cache_key, self.redis_client)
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
        logger.info("CACHE MISS: retrieved %s from PostgreSQL", table_name)

        try:
            serialized_records: bytes = orjson.dumps(records, default=set_orjson_dtype_default)
            await write_to_redis_cache(
                serialized_records,
                cache_key,
                self.redis_client,
            )
        except TypeError as e:
            logger.warning("Failed to serialize records for Redis cache: %s", e)

        return records

    async def get_all_records_from_one_table_stream(
        self, table_name: str, select_cols: list[str], cursor: datetime | None = None
    ) -> AsyncGenerator[dict[str, Any]]:
        """Streams records from a single table ordered ascending by ``created_at``.

        Args:
            table_name: Name of the database table to query.
            select_cols: Column names to select from the table.
            cursor: Optional ``created_at`` timestamp cursor used to resume
                streaming records created strictly after this timestamp.

        Yields:
            A dictionary representing a single database row.

        Raises:
            ResourceNotFoundError: If ``table_name`` or any column in
                ``select_cols`` does not exist in ``metadata``.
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

        logger.info("SUCCESS: retrieved data from %s", table_name)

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
        """Fetches trade records enriched with product and counterparty details.

        Validates requested table and column names against metadata, checks
        Redis for a cached result, and falls back to querying PostgreSQL by
        joining ``oltp.trades`` with ``oltp.products`` and
        ``oltp.counterparties`` ordered ascending by ``created_at``.

        Args:
            trades_to_select_cols: Column names to select from ``oltp.trades``.
            products_to_select_cols: Column names to select from
                ``oltp.products``.
            counterparty_to_select_cols: Column names to select from
                ``oltp.counterparties``.
            direction_filter_values: Optional list of trade direction values
                used to filter ``oltp.trades.direction``.
            counterparty_id_filter_values: Optional list of counterparty IDs
                used to filter ``oltp.trades.counterparty_id``.
            limit: Maximum number of records to return. Defaults to 1000.
            cursor: Optional ``created_at`` timestamp cursor; when provided,
                only trades created strictly after this timestamp are returned.

        Returns:
            A list of dictionaries containing the selected columns labeled as
            ``"<table_name>_<column_name>"``.

        Raises:
            ResourceNotFoundError: If any requested table or column does not
                exist in ``metadata``.
        """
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
            ENRICHED_TRADES_CACHE_TABLE,
        )

        cached_records = await check_for_redis_cache_hit(cache_key, self.redis_client)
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
        logger.info("CACHE MISS: retrieved %s from PostgreSQL", cache_key)

        try:
            serialized_records: bytes = orjson.dumps(records, default=set_orjson_dtype_default)
            await write_to_redis_cache(serialized_records, cache_key, self.redis_client)
        except TypeError as e:
            logger.warning("Failed to serialize records for Redis cache: %s", e)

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
        """Fetches delivery records enriched with trade, location, and shipment details.

        Validates requested table and column names against metadata, checks
        Redis for a cached result, and falls back to querying PostgreSQL by
        joining ``oltp.deliveries`` with ``oltp.trades``, ``oltp.locations``,
        and ``oltp.shipments`` ordered ascending by ``created_at``.

        Args:
            deliveries_to_select_cols: Column names to select from
                ``oltp.deliveries``.
            trades_to_select_cols: Column names to select from ``oltp.trades``.
            locations_to_select_cols: Column names to select from
                ``oltp.locations``.
            shipments_to_select_cols: Column names to select from
                ``oltp.shipments``.
            status_filter_values: Optional list of delivery status values used
                to filter ``oltp.deliveries.status``.
            delivery_date_filter_values: Optional list of delivery dates used to
                filter ``oltp.deliveries.delivery_date``.
            limit: Maximum number of records to return. Defaults to 1000.
            cursor: Optional ``created_at`` timestamp cursor; when provided,
                only deliveries created strictly after this timestamp are
                returned.

        Returns:
            A list of dictionaries containing the selected columns labeled as
            ``"<table_name>_<column_name>"``.

        Raises:
            ResourceNotFoundError: If any requested table or column does not
                exist in ``metadata``.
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
            ENRICHED_DELIVERIES_CACHE_TABLE,
        )

        cached_records = await check_for_redis_cache_hit(cache_key, self.redis_client)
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
        logger.info("CACHE MISS: retrieved %s from PostgreSQL", cache_key)

        try:
            serialized_records: bytes = orjson.dumps(records, default=set_orjson_dtype_default)
            await write_to_redis_cache(serialized_records, cache_key, self.redis_client)
        except TypeError as e:
            logger.warning("Failed to serialize records for Redis cache: %s", e)

        return records

    async def insert_records_into_table(
        self,
        table_name: str,
        records: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Inserts one or more records into a table and invalidates its cache.

        Args:
            table_name: Target database table name.
            records: List of column-value mappings representing rows to insert.

        Returns:
            A list of dictionaries representing the newly inserted rows.

        Raises:
            ResourceNotFoundError: If ``table_name`` or any input column does
                not exist in ``metadata``.
            RecordConflictError: If the insert violates a database integrity
                constraint.
            InvalidRecordDataError: If any column value has an invalid data type
                or format.
        """
        input_cols: list[str] = list(records[0].keys())
        query_metadata_inputs_checker = QueryMetadataInputsChecker(
            self.metadata, [table_name], [input_cols]
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()

        table: Table = self.metadata.tables[table_name]
        stmt = insert(table).values(records).returning(table)

        try:
            result = await self.connection.execute(stmt)
            await self.connection.commit()
        except IntegrityError as err:
            await self.connection.rollback()
            error_msg: str = f"Insert into '{table_name}' violated a database constraint."
            raise RecordConflictError(error_msg) from err
        except (DataError, StatementError) as err:
            await self.connection.rollback()
            error_msg: str = f"Invalid column data type or value format for '{table_name}'."
            raise InvalidRecordDataError(error_msg) from err

        inserted_records: list[dict[str, Any]] = get_records_from_result(result)
        await invalidate_table_cache(table_name, self.redis_client)
        logger.info("INSERT: added %d record(s) into %s", len(inserted_records), table_name)

        return inserted_records

    async def update_record_in_table(
        self,
        table_name: str,
        record_id: int,
        record: dict[str, Any],
    ) -> dict[str, Any]:
        """Updates a single record by ID and invalidates the table cache.

        Automatically sets ``updated_at`` to the database server timestamp if the
        target table defines an ``updated_at`` column.

        Args:
            table_name: Target database table name.
            record_id: Primary key ID of the record to update.
            record: Column-value pairs to update.

        Returns:
            A dictionary representing the updated row.

        Raises:
            ResourceNotFoundError: If ``table_name`` or any column in
                ``record`` does not exist in ``metadata``.
            RecordConflictError: If the update violates a database integrity
                constraint.
            InvalidRecordDataError: If any column value has an invalid data type
                or format.
            RecordNotFoundError: If no row with ``record_id`` exists in
                ``table_name``.
        """
        input_cols: list[str] = list(record.keys())
        query_metadata_inputs_checker = QueryMetadataInputsChecker(
            self.metadata, [table_name], [input_cols]
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()

        table: Table = self.metadata.tables[table_name]
        values_to_update: dict[str, Any] = dict(record)
        if "updated_at" in table.c:
            values_to_update["updated_at"] = functions.now()

        stmt = (
            update(table).where(table.c.id == record_id).values(**values_to_update).returning(table)
        )

        try:
            result = await self.connection.execute(stmt)
            await self.connection.commit()
        except IntegrityError as err:
            await self.connection.rollback()
            error_msg: str = f"Update on '{table_name}' violated a database constraint."
            raise RecordConflictError(error_msg) from err
        except (DataError, StatementError) as err:
            await self.connection.rollback()
            error_msg: str = f"Invalid column data type or value format for '{table_name}'."
            raise InvalidRecordDataError(error_msg) from err

        updated_records: list[dict[str, Any]] = get_records_from_result(result)
        if not updated_records:
            error_msg: str = f"Record with id '{record_id}' not found in '{table_name}'."
            raise RecordNotFoundError(error_msg)

        updated_record: dict[str, Any] = updated_records[0]
        await invalidate_table_cache(table_name, self.redis_client)
        logger.info("UPDATE: updated id=%s in %s", record_id, table_name)

        return updated_record

    async def delete_record_from_table(
        self,
        table_name: str,
        record_id: int,
    ) -> dict[str, Any]:
        """Deletes a single record by ID and invalidates the table cache.

        Args:
            table_name: Target database table name.
            record_id: Primary key ID of the record to delete.

        Returns:
            A dictionary representing the deleted row.

        Raises:
            ResourceNotFoundError: If ``table_name`` or its ``id`` column does
                not exist in ``metadata``.
            RecordConflictError: If the deletion violates a database integrity
                constraint (for example, a foreign-key reference).
            InvalidRecordDataError: If ``record_id`` has an invalid format for
                ``table_name``.
            RecordNotFoundError: If no row with ``record_id`` exists in
                ``table_name``.
        """
        query_metadata_inputs_checker = QueryMetadataInputsChecker(
            self.metadata, [table_name], [["id"]]
        )
        query_metadata_inputs_checker.check_query_metadata_inputs()

        table: Table = self.metadata.tables[table_name]
        stmt = delete(table).where(table.c.id == record_id).returning(table)

        try:
            result = await self.connection.execute(stmt)
            await self.connection.commit()
        except IntegrityError as err:
            await self.connection.rollback()
            error_msg: str = f"Delete on '{table_name}' violated a database constraint."
            raise RecordConflictError(error_msg) from err
        except (DataError, StatementError) as err:
            await self.connection.rollback()
            error_msg: str = f"Invalid identifier format for '{table_name}'."
            raise InvalidRecordDataError(error_msg) from err

        deleted_records: list[dict[str, Any]] = get_records_from_result(result)
        if not deleted_records:
            error_msg: str = f"Record with id '{record_id}' not found in '{table_name}'."
            raise RecordNotFoundError(error_msg)

        deleted_record: dict[str, Any] = deleted_records[0]
        await invalidate_table_cache(table_name, self.redis_client)
        logger.info("DELETE: deleted id=%s from %s", record_id, table_name)

        return deleted_record
