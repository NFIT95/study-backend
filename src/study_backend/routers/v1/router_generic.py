"""Module for generic database record API routes!"""

import asyncio
from datetime import datetime
from typing import Annotated, Any

import orjson
from fastapi import APIRouter, Depends, Path, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from study_backend.dependencies import limiter
from study_backend.routers.v1.auth.dependencies import get_current_active_user
from study_backend.routers.v1.auth.schemas import UserRecord
from study_backend.routers.v1.dependencies import get_query_cursor_from_header, get_query_service
from study_backend.routers.v1.queries import QueryService
from study_backend.routers.v1.queries_utils import (
    get_paginated_response_data,
    set_orjson_dtype_default,
)
from study_backend.routers.v1.schemas import (
    CursorPaginationParams,
    InputInsertRecords,
    InputSelectCols,
    InputUpdateRecord,
)
from study_backend.routers.v1.utils import check_table_names, ensure_created_at_in_select_cols

router = APIRouter(tags=["Generic Records v1"])


@router.get(
    "/create_records/{table_name}",
    status_code=status.HTTP_200_OK,
    summary="Query a single table",
    response_description="A JSON object containing the requested columns as a list of dictionaries.",
    operation_id="create_generic_table_records",
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "description": "Invalid query parameters or duplicates requested."
        },
        status.HTTP_401_UNAUTHORIZED: {"description": "Invalid or expired token."},
        status.HTTP_403_FORBIDDEN: {"description": "User account is inactive."},
        status.HTTP_404_NOT_FOUND: {
            "description": "The requested table or column does not exist in the schema."
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "description": "Internal database execution error."
        },
    },
)
@limiter.limit("60/minute")
async def get_single_table_records(  # pylint: disable=too-many-positional-arguments
    request: Request,  # noqa: ARG001
    table_name: Annotated[
        str,
        Path(
            title="Database Table Name",
            description="The exact name of the database table to query.",
            min_length=2,
            max_length=63,
            examples=["products", "transport_assets"],
        ),
    ],
    db_request: Annotated[InputSelectCols, Query()],
    pagination: Annotated[CursorPaginationParams, Query()],
    service: Annotated[QueryService, Depends(get_query_service)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa: ARG001
) -> dict[str, Any]:
    """Get specific columns from a single table dynamically.

    Args:
        request (Request): The incoming HTTP request.
        table_name (str): The name of the database table to query.
        db_request (InputSelectCols): The request payload containing selected columns.
        pagination (CursorPaginationParams): Pagination parameters for the query.
        service (QueryService): The query service instance.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        dict[str, Any]: A dictionary containing the requested records and pagination metadata.
    """
    check_table_names(table_name, service)
    ensure_created_at_in_select_cols(db_request.select_cols, service)

    records: list[dict[str, Any]] = await service.get_all_records_from_one_table(
        table_name=table_name,
        select_cols=db_request.select_cols,
        limit=pagination.limit + 1,
        cursor=pagination.cursor,
    )

    paginated_response_data: dict[str, Any] = get_paginated_response_data(
        records,
        pagination.limit,
        "created_at",
    )

    return paginated_response_data


@router.get(
    "/create_records/{table_name}/stream",
    status_code=status.HTTP_200_OK,
    summary="Stream generic table records via SSE",
    response_description="A Server-Sent Events stream of database records.",
    operation_id="stream_create_generic_table_records",
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "description": "Invalid query parameters or duplicates requested."
        },
        status.HTTP_401_UNAUTHORIZED: {"description": "Invalid or expired token."},
        status.HTTP_403_FORBIDDEN: {"description": "User account is inactive."},
        status.HTTP_404_NOT_FOUND: {
            "description": "The requested table or column does not exist in the schema."
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "description": "Internal database execution error."
        },
    },
)
@limiter.limit("60/minute")
async def get_single_table_records_stream(  # pylint: disable=too-many-positional-arguments
    request: Request,
    table_name: Annotated[
        str,
        Path(
            title="Database Table Name",
            description="The exact name of the database table to query.",
            min_length=2,
            max_length=63,
            examples=["products", "transport_assets"],
        ),
    ],
    db_request: Annotated[InputSelectCols, Query()],
    service: Annotated[QueryService, Depends(get_query_service)],
    cursor_dt: Annotated[datetime | None, Depends(get_query_cursor_from_header)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa ARG001
) -> StreamingResponse:
    """Stream specific columns from a single table dynamically using SSE.

    Args:
        request (Request): The incoming HTTP request.
        table_name (str): The name of the database table to query.
        db_request (InputSelectCols): The request payload containing selected columns.
        service (QueryService): The query service instance.
        cursor_dt (datetime | None): The cursor timestamp for pagination.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        StreamingResponse: A streaming response that yields database records as SSE events.

    Yields:
        bytes: SSE formatted bytes containing the database record or error information.

    Raises:
        HTTPException: If the table name is not in the list of allowed tables or if 'created_at' is not included in the selected columns.
    """
    check_table_names(table_name, service)
    ensure_created_at_in_select_cols(db_request.select_cols, service)

    async def event_generator():
        try:
            async for row in service.get_all_records_from_one_table_stream(
                table_name=table_name,
                select_cols=db_request.select_cols,
                cursor=cursor_dt,
            ):
                if await request.is_disconnected():
                    service.logger.info("Client disconnected. Halting stream for %s.", table_name)
                    break

                raw_cursor = row["created_at"]
                formatted_cursor = (
                    raw_cursor.isoformat() if isinstance(raw_cursor, datetime) else str(raw_cursor)
                )

                row_cursor_bytes = formatted_cursor.encode("utf-8")
                json_bytes = orjson.dumps(row, default=set_orjson_dtype_default)

                yield b"id: " + row_cursor_bytes + b"\ndata: " + json_bytes + b"\n\n"

        except asyncio.CancelledError:
            service.logger.info("Stream cancelled for %s.", table_name)
            raise

        except KeyError as e:
            service.logger.warning("Table or column not found: %s", e)
            error_payload = orjson.dumps({"status": 404, "detail": "Table or column not found."})
            yield b"event: error\ndata: " + error_payload + b"\n\n"

        except ValueError as e:
            service.logger.warning("Invalid stream query parameter: %s", e)
            error_payload = orjson.dumps({"status": 400, "detail": str(e)})
            yield b"event: error\ndata: " + error_payload + b"\n\n"

        except SQLAlchemyError:
            service.logger.exception("Database stream failed for %s", table_name)
            error_payload = orjson.dumps(
                {"status": 500, "detail": "An internal database error occurred."}
            )
            yield b"event: error\ndata: " + error_payload + b"\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "private, no-store",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/create_records/{table_name}",
    status_code=status.HTTP_201_CREATED,
    summary="Insert records into a single table",
    response_description="A JSON object containing the newly created records.",
    operation_id="create_generic_table_records",
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "description": "Invalid payload, unknown column, or invalid column data type."
        },
        status.HTTP_401_UNAUTHORIZED: {"description": "Invalid or expired token."},
        status.HTTP_403_FORBIDDEN: {"description": "User account is inactive."},
        status.HTTP_404_NOT_FOUND: {
            "description": "The requested table or column does not exist in the schema."
        },
        status.HTTP_409_CONFLICT: {
            "description": "Record violates a unique or foreign-key constraint."
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "description": "Internal database execution error."
        },
    },
)
@limiter.limit("30/minute")
async def create_single_table_records(  # pylint: disable=too-many-positional-arguments
    request: Request,  # noqa: ARG001
    table_name: Annotated[
        str,
        Path(
            title="Database Table Name",
            description="The exact name of the database table to insert records into.",
            min_length=2,
            max_length=63,
            examples=["products", "transport_assets"],
        ),
    ],
    payload: InputInsertRecords,
    service: Annotated[QueryService, Depends(get_query_service)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa: ARG001
) -> dict[str, Any]:
    """Insert one or more records into a single table dynamically.

    Args:
        request (Request): The incoming HTTP request.
        table_name (str): The name of the database table to insert into.
        payload (InputInsertRecords): The request body containing records to insert.
        service (QueryService): The query service instance.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        dict[str, Any]: A dictionary containing the inserted records and metadata.
    """
    check_table_names(table_name, service)

    inserted_records: list[dict[str, Any]] = await service.insert_records_into_table(
        table_name=table_name,
        records=payload.records,
    )

    response_data: dict[str, Any] = {
        "data": inserted_records,
        "metadata": {
            "inserted_count": len(inserted_records),
        },
    }

    return response_data


@router.put(
    "/update_records/{table_name}/{record_id}",
    status_code=status.HTTP_200_OK,
    summary="Update a record in a single table",
    response_description="A JSON object containing the updated record.",
    operation_id="update_generic_table_record",
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "description": "Invalid payload, unknown column, or invalid column data type."
        },
        status.HTTP_401_UNAUTHORIZED: {"description": "Invalid or expired token."},
        status.HTTP_403_FORBIDDEN: {"description": "User account is inactive."},
        status.HTTP_404_NOT_FOUND: {
            "description": "The requested table, column, or record ID does not exist."
        },
        status.HTTP_409_CONFLICT: {
            "description": "Update violates a unique or foreign-key constraint."
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "description": "Internal database execution error."
        },
    },
)
@limiter.limit("30/minute")
async def update_single_table_record(  # pylint: disable=too-many-positional-arguments
    request: Request,  # noqa: ARG001
    table_name: Annotated[
        str,
        Path(
            title="Database Table Name",
            description="The exact name of the database table containing the record.",
            min_length=2,
            max_length=63,
            examples=["products", "transport_assets"],
        ),
    ],
    record_id: Annotated[
        int,
        Path(
            title="Record ID",
            description="The primary key ID of the record to update.",
            ge=1,
            examples=[1],
        ),
    ],
    payload: InputUpdateRecord,
    service: Annotated[QueryService, Depends(get_query_service)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa: ARG001
) -> dict[str, Any]:
    """Update a single record by ID in a table dynamically.

    Args:
        request (Request): The incoming HTTP request.
        table_name (str): The name of the database table to update.
        record_id (int): The primary key ID of the record to update.
        payload (InputUpdateRecord): The request body containing fields to update.
        service (QueryService): The query service instance.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        dict[str, Any]: A dictionary containing the updated record and metadata.
    """
    check_table_names(table_name, service)

    updated_record: dict[str, Any] = await service.update_record_in_table(
        table_name=table_name,
        record_id=record_id,
        record=payload.record,
    )

    response_data: dict[str, Any] = {
        "data": updated_record,
        "metadata": {
            "updated_count": 1,
        },
    }

    return response_data


@router.delete(
    "/delete_records/{table_name}/{record_id}",
    status_code=status.HTTP_200_OK,
    summary="Delete a record from a single table",
    response_description="A JSON object containing the deleted record.",
    operation_id="delete_generic_table_record",
    responses={
        status.HTTP_400_BAD_REQUEST: {
            "description": "Invalid identifier format or request parameters."
        },
        status.HTTP_401_UNAUTHORIZED: {"description": "Invalid or expired token."},
        status.HTTP_403_FORBIDDEN: {"description": "User account is inactive."},
        status.HTTP_404_NOT_FOUND: {
            "description": "The requested table or record ID does not exist."
        },
        status.HTTP_409_CONFLICT: {
            "description": "Record cannot be deleted because it is referenced by another table."
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "description": "Internal database execution error."
        },
    },
)
@limiter.limit("30/minute")
async def delete_single_table_record(  # pylint: disable=too-many-positional-arguments
    request: Request,  # noqa: ARG001
    table_name: Annotated[
        str,
        Path(
            title="Database Table Name",
            description="The exact name of the database table containing the record.",
            min_length=2,
            max_length=63,
            examples=["products", "transport_assets"],
        ),
    ],
    record_id: Annotated[
        int,
        Path(
            title="Record ID",
            description="The primary key ID of the record to delete.",
            ge=1,
            examples=[1],
        ),
    ],
    service: Annotated[QueryService, Depends(get_query_service)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa: ARG001
) -> dict[str, Any]:
    """Delete a single record by ID from a table dynamically.

    Args:
        request (Request): The incoming HTTP request.
        table_name (str): The name of the database table to delete from.
        record_id (int): The primary key ID of the record to delete.
        service (QueryService): The query service instance.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        dict[str, Any]: A dictionary containing the deleted record and metadata.
    """
    check_table_names(table_name, service)

    deleted_record: dict[str, Any] = await service.delete_record_from_table(
        table_name=table_name,
        record_id=record_id,
    )

    response_data: dict[str, Any] = {
        "data": deleted_record,
        "metadata": {
            "deleted_count": 1,
        },
    }

    return response_data
