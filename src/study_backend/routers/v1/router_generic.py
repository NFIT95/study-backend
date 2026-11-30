"""Module for generic database record API routes!"""

import asyncio
from datetime import datetime
from typing import Annotated, Any

import orjson
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from study_backend.dependencies import limiter
from study_backend.routers.v1.auth.dependencies import get_current_active_user
from study_backend.routers.v1.auth.schemas import UserRecord
from study_backend.routers.v1.dependencies import get_query_cursor_from_header, get_query_service
from study_backend.routers.v1.queries import QueryService
from study_backend.routers.v1.schemas import CursorPaginationParams, InputSingleTableQuery
from study_backend.routers.v1.utils import check_table_names, ensure_created_at_in_select_cols

router = APIRouter(tags=["Generic Records v1"])


@router.get(
    "/records/{table_name}",
    status_code=status.HTTP_200_OK,
    summary="Query a single table",
    response_description="A JSON object containing the requested columns as a list of dictionaries.",
    operation_id="get_generic_table_records",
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
    response: Response,
    table_name: Annotated[
        str,
        Path(
            title="Database Table Name",
            description="The exact name of the database table to query.",
            min_length=2,
            max_length=63,
            pattern=r"^[a-z_][a-z0-9_]*$",
            examples=["products", "transport_assets"],
        ),
    ],
    db_request: Annotated[InputSingleTableQuery, Query()],
    pagination: Annotated[CursorPaginationParams, Query()],
    service: Annotated[QueryService, Depends(get_query_service)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa ARG001
) -> dict[str, Any]:
    """Fetch specific columns from a single table dynamically.

    Args:
        request (Request): The incoming HTTP request.
        response (Response): The outgoing HTTP response.
        table_name (str): The name of the database table to query.
        db_request (InputSingleTableQuery): The request payload containing selected columns.
        pagination (CursorPaginationParams): Pagination parameters for the query.
        service (QueryService): The query service instance.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        dict[str, Any]: A dictionary containing the requested records and pagination metadata.

    Raises:
        HTTPException: If the table name is not in the list of allowed tables or if 'created_at' is not included in the selected columns.
    """
    has_more: bool = False

    check_table_names(table_name, service)
    ensure_created_at_in_select_cols(db_request.select_cols, service)

    try:
        records = await service.get_all_records_from_one_table(
            table_name=table_name,
            select_cols=db_request.select_cols,
            limit=pagination.limit + 1,
            cursor=pagination.cursor,
        )

        if len(records) > pagination.limit:
            records = records[:-1]
            has_more = True

        raw_next_cursor = (
            records[-1][f"{table_name}_created_at"] if has_more and len(records) > 0 else None
        )

        response.headers["Cache-Control"] = "private, no-store"

        if raw_next_cursor and isinstance(raw_next_cursor, datetime):
            formatted_cursor = raw_next_cursor.isoformat()
        else:
            formatted_cursor = raw_next_cursor

        return {
            "data": records,
            "metadata": {
                "limit": pagination.limit,
                "next_cursor": formatted_cursor,
                "has_more": has_more,
            },
        }

    except KeyError as e:
        error_msg: str = "Table or column not found."
        service.logger.warning(error_msg)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=error_msg) from e

    except ValueError as e:
        service.logger.warning(str(e))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    except SQLAlchemyError as e:
        log_msg: str = f"Database query failed: {e}"
        service.logger.exception(log_msg)
        error_msg: str = "An internal database error occurred."
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=error_msg
        ) from e


@router.get(
    "/records/{table_name}/stream",
    status_code=status.HTTP_200_OK,
    summary="Stream generic table records via SSE",
    response_description="A Server-Sent Events stream of database records.",
    operation_id="stream_generic_table_records",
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
            pattern=r"^[a-z_][a-z0-9_]*$",
            examples=["products", "transport_assets"],
        ),
    ],
    db_request: Annotated[InputSingleTableQuery, Depends()],
    service: Annotated[QueryService, Depends(get_query_service)],
    cursor_dt: Annotated[datetime | None, Depends(get_query_cursor_from_header)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa ARG001
) -> StreamingResponse:
    """Stream specific columns from a single table dynamically using SSE.

    Args:
        request (Request): The incoming HTTP request.
        table_name (str): The name of the database table to query.
        db_request (InputSingleTableQuery): The request payload containing selected columns.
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
                    service.logger.info(f"Client disconnected. Halting stream for {table_name}.")
                    break

                raw_cursor = row[f"{table_name}_created_at"]
                formatted_cursor = (
                    raw_cursor.isoformat() if isinstance(raw_cursor, datetime) else str(raw_cursor)
                )

                row_cursor_bytes = formatted_cursor.encode("utf-8")
                json_bytes = orjson.dumps(row)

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
