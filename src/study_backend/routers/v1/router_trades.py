"""Module for trades database record API routes!"""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status

from study_backend.dependencies import limiter
from study_backend.routers.v1.auth.dependencies import get_current_active_user
from study_backend.routers.v1.auth.schemas import UserRecord
from study_backend.routers.v1.dependencies import get_query_service
from study_backend.routers.v1.queries import QueryService
from study_backend.routers.v1.queries_utils import get_paginated_response_data
from study_backend.routers.v1.schemas import (
    CursorPaginationParams,
    InputDeliveryEnriched,
    InputTradeEnriched,
)
from study_backend.routers.v1.utils import ensure_created_at_in_select_cols

router = APIRouter(tags=["Trades Records v1"])


@router.get(
    "/get_trades_records_enriched",
    status_code=status.HTTP_200_OK,
    summary="Query trades records enriched.",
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
    db_request: Annotated[InputTradeEnriched, Query()],
    pagination: Annotated[CursorPaginationParams, Query()],
    service: Annotated[QueryService, Depends(get_query_service)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa: ARG001
) -> dict[str, Any]:
    """Fetch enriched trades records.

    Args:
        request (Request): The incoming HTTP request.
        db_request (InputTradeEnriched): The request payload.
        pagination (CursorPaginationParams): Pagination parameters for the query.
        service (QueryService): The query service instance.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        dict[str, Any]: A dictionary containing the requested records and pagination metadata.
    """
    # created_at is necessary for trades columns only
    ensure_created_at_in_select_cols(db_request.trades_to_select_cols, service)

    records: list[dict[str, Any]] = await service.get_trades_enriched(
        trades_to_select_cols=db_request.trades_to_select_cols,
        products_to_select_cols=db_request.products_to_select_cols,
        counterparty_to_select_cols=db_request.counterparty_to_select_cols,
        direction_filter_values=db_request.direction_filter_values,
        counterparty_id_filter_values=db_request.counterparty_id_filter_values,
        limit=pagination.limit + 1,
        cursor=pagination.cursor,
    )

    paginated_response_data: dict[str, Any] = get_paginated_response_data(
        records, pagination.limit, "trades_created_at"
    )

    return paginated_response_data


@router.get(
    "/get_deliveries_records_enriched",
    status_code=status.HTTP_200_OK,
    summary="Query deliveries records enriched.",
    response_description="A JSON object containing the requested columns as a list of dictionaries.",
    operation_id="get_deliveries_records_enriched",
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
async def get_deliveries_enriched(  # pylint: disable=too-many-positional-arguments
    request: Request,  # noqa: ARG001
    db_request: Annotated[InputDeliveryEnriched, Query()],
    pagination: Annotated[CursorPaginationParams, Query()],
    service: Annotated[QueryService, Depends(get_query_service)],
    current_user: Annotated[UserRecord, Depends(get_current_active_user)],  # noqa: ARG001
) -> dict[str, Any]:
    """Fetch enriched deliveries records.

    Args:
        request (Request): The incoming HTTP request.
        db_request (InputDeliveryEnriched): The request payload.
        pagination (CursorPaginationParams): Pagination parameters for the query.
        service (QueryService): The query service instance.
        current_user (UserRecord): The currently authenticated user.

    Returns:
        dict[str, Any]: A dictionary containing the requested records and pagination metadata.
    """
    # created_at is necessary for deliveries columns only
    ensure_created_at_in_select_cols(db_request.deliveries_to_select_cols, service)

    records: list[dict[str, Any]] = await service.get_deliveries_enriched(
        deliveries_to_select_cols=db_request.deliveries_to_select_cols,
        trades_to_select_cols=db_request.trades_to_select_cols,
        locations_to_select_cols=db_request.locations_to_select_cols,
        shipments_to_select_cols=db_request.shipments_to_select_cols,
        status_filter_values=db_request.status_filter_values,
        delivery_date_filter_values=db_request.delivery_date_filter_values,
        limit=pagination.limit + 1,
        cursor=pagination.cursor,
    )

    paginated_response_data: dict[str, Any] = get_paginated_response_data(
        records, pagination.limit, "deliveries_created_at"
    )

    return paginated_response_data
