"""Module for trades database record API routes!"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import Response

from study_backend.dependencies import limiter
from study_backend.routers.v1.auth.dependencies import get_current_active_user
from study_backend.routers.v1.auth.schemas import UserRecord
from study_backend.routers.v1.dependencies import get_query_service
from study_backend.routers.v1.queries import QueryService
from study_backend.routers.v1.queries_utils import get_data_for_response, get_formatted_cursor
from study_backend.routers.v1.schemas import (
    CursorPaginationParams,
    InputSelectCols,
    InputTradeEnrichFilterCols,
)
from study_backend.routers.v1.utils import ensure_created_at_in_select_cols

router = APIRouter(tags=["Trades Records v1"])


@router.get(
    "/trades_records_enriched/{table_name}",
    status_code=status.HTTP_200_OK,
    summary="Query a single table",
    response_description="A JSON object containing the requested columns as a list of dictionaries.",
    operation_id="get_trades_records_enriched",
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
async def get_trades_enriched(  # pylint: disable=too-many-positional-arguments
    request: Request,  # noqa: ARG001
    response: Response,
    db_request: Annotated[InputSelectCols, Query()],
    dq_request_filters: Annotated[InputTradeEnrichFilterCols, Query()],
    pagination: Annotated[CursorPaginationParams, Query()],
    service: Annotated[QueryService, Depends(get_query_service)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa ARG001
) -> dict[str, Any]:
    """Fetch specific columns from a single table dynamically.

    Args:
        request (Request): The incoming HTTP request.
        response (Response): The outgoing HTTP response.
        table_name (str): The name of the database table to query.
        db_request (InputSelectCols): The request payload containing selected columns.
        pagination (CursorPaginationParams): Pagination parameters for the query.
        service (QueryService): The query service instance.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        dict[str, Any]: A dictionary containing the requested records and pagination metadata.

    Raises:
        HTTPException: If the table name is not in the list of allowed tables or if 'created_at' is not included in the selected columns.
    """
    has_more: bool = False
    ensure_created_at_in_select_cols(db_request.select_cols, service)

    records: list[dict[str, Any]] = await service.get_trades_enriched(
        select_cols=db_request.select_cols,
        direction_filter_values=dq_request_filters.direction_filter_values,
        counterparty_id_filter_values=dq_request_filters.counterparty_id_filter_values,
        limit=pagination.limit + 1,
        cursor=pagination.cursor,
    )

    formatted_cursor: str | None = get_formatted_cursor(records, pagination.limit, has_more)

    response.headers["Cache-Control"] = "private, no-store"

    data: dict[str, Any] = get_data_for_response(
        records,
        pagination.limit,
        formatted_cursor,
        has_more,
    )

    return data
