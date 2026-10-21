"""Module for generic database record API routes!"""

from datetime import datetime
from typing import Annotated, Any

import orjson
from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from study_backend.database.queries import QueryService
from study_backend.dependencies import get_query_cursor_from_header, get_query_service, limiter
from study_backend.schemas import CursorPaginationParams, InputSingleTableQuery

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
        status.HTTP_404_NOT_FOUND: {
            "description": "The requested table or column does not exist in the schema."
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "description": "Internal database execution error."
        },
    },
)
@limiter.limit("60/minute")
async def get_single_table_records(
    request: Request,  # noqa: ARG001
    table_name: Annotated[
        str,
        Path(
            title="Database Table Name",
            description="The exact name of the database table to query.",
            min_length=2,
            max_length=63,  # postgresql identifier length limit
            pattern=r"^[a-z_][a-z0-9_]*$",
            examples=["products", "transport_assets"],
        ),
    ],
    db_request: Annotated[
        InputSingleTableQuery,
        Depends(),
    ],
    pagination: Annotated[CursorPaginationParams, Depends()],
    service: Annotated[
        QueryService,
        Depends(get_query_service),
    ],
) -> dict[str, Any]:
    """Fetch specific columns from a single table dynamically.

    Example: GET /records/products?select_cols=id&select_cols=name
    """
    try:
        if "created_at" not in db_request.select_cols:
            db_request.select_cols.append("created_at")

        records = await service.get_all_records_from_one_table(
            table_name=table_name,
            select_cols=db_request.select_cols,
            limit=pagination.limit,
            cursor=pagination.cursor,
        )

        next_cursor = records[-1]["created_at"] if len(records) > 0 else None

        return {
            "data": records,
            "metadata": {
                "limit": pagination.limit,
                "next_cursor": next_cursor.isoformat() if next_cursor else None,
                "has_more": len(records) == pagination.limit,
            },
        }

    except KeyError as e:
        error_msg: str = f"Resource not found: '{e.args[0]}' is not a valid table or column."
        service.logger.error(error_msg)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=error_msg) from e

    except ValueError as e:
        service.logger.error(str(e))
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e

    except SQLAlchemyError as e:
        log_msg: str = (
            f"Database query failed: {e}"  # separate message to not leak database credentials
        )
        service.logger.error(log_msg)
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
        status.HTTP_404_NOT_FOUND: {
            "description": "The requested table or column does not exist in the schema."
        },
        status.HTTP_500_INTERNAL_SERVER_ERROR: {
            "description": "Internal database execution error."
        },
    },
)
@limiter.limit("60/minute")
async def get_single_table_records_stream(
    request: Request,
    table_name: Annotated[
        str,
        Path(
            title="Database Table Name",
            description="The exact name of the database table to stream.",
            min_length=2,
            max_length=63,
            pattern=r"^[a-z_][a-z0-9_]*$",
            examples=["products", "transport_assets"],
        ),
    ],
    db_request: Annotated[
        InputSingleTableQuery,
        Depends(),
    ],
    service: Annotated[
        QueryService,
        Depends(get_query_service),
    ],
    cursor_dt: Annotated[
        datetime | None, Depends(get_query_cursor_from_header)
    ],  # cursor pagination on stream
) -> StreamingResponse:
    """Stream specific columns from a single table dynamically using SSE.

    Example: GET /records/products/stream?select_cols=id&select_cols=name
    """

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

                row_cursor = row["created_at"].isoformat().encode("utf-8")
                json_bytes = orjson.dumps(row)
                yield b"id: " + row_cursor + b"\n"
                yield b"data: " + json_bytes + b"\n\n"

        except KeyError as e:
            error_msg: str = f"Resource not found: '{e.args[0]}' is not a valid table or column."
            service.logger.error(error_msg)
            error_payload = orjson.dumps({"status": 404, "detail": error_msg})
            yield b"event: error\ndata: " + error_payload + b"\n\n"

        except ValueError as e:
            service.logger.error(str(e))
            error_payload = orjson.dumps({"status": 400, "detail": str(e)})
            yield b"event: error\ndata: " + error_payload + b"\n\n"

        except SQLAlchemyError as e:
            service.logger.error(f"Database stream failed: {e}")
            error_payload = orjson.dumps(
                {"status": 500, "detail": "An internal database error occurred."}
            )
            yield b"event: error\ndata: " + error_payload + b"\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")
