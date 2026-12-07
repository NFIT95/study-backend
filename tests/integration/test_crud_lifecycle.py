"""Module to store integration tests for full CRUD lifecycle and PostgreSQL constraints."""

import httpx
import pytest
import sqlalchemy as sa

pytestmark = pytest.mark.integration


async def test_full_crud_lifecycle_on_units_of_measure(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
    sync_db_engine: sa.Engine,
) -> None:
    """Verify POST, GET, PUT, and DELETE end-to-end against PostgreSQL.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
        sync_db_engine: Synchronous SQLAlchemy engine used for teardown cleanup.
    """
    created_id: int | None = None
    try:
        # create a new unit record
        create_resp = await app_client.post(
            "/v1/create_records/oltp.units_of_measure",
            headers=auth_headers,
            json={"records": [{"code": "ITST", "description": "Integration Test Unit"}]},
        )
        assert create_resp.status_code == 201, create_resp.text
        create_body = create_resp.json()
        assert create_body["metadata"]["inserted_count"] == 1
        created_row = create_body["data"][0]
        created_id = created_row["id"]
        assert created_row["code"] == "ITST"
        assert created_row["created_at"] is not None
        assert created_row["updated_at"] is None

        # read back the created record
        get_resp = await app_client.get(
            "/v1/get_records/oltp.units_of_measure",
            headers=auth_headers,
            params={"select_cols": ["id", "code", "description", "created_at", "updated_at"]},
        )
        assert get_resp.status_code == 200
        matching = [row for row in get_resp.json()["data"] if row["id"] == created_id]
        assert len(matching) == 1
        assert matching[0]["description"] == "Integration Test Unit"

        # update description and check server-managed updated_at
        update_resp = await app_client.put(
            f"/v1/update_records/oltp.units_of_measure/{created_id}",
            headers=auth_headers,
            json={"record": {"description": "Updated Integration Unit"}},
        )
        assert update_resp.status_code == 200, update_resp.text
        update_body = update_resp.json()
        assert update_body["metadata"]["updated_count"] == 1
        assert update_body["data"]["description"] == "Updated Integration Unit"
        assert update_body["data"]["updated_at"] is not None

        # delete the record
        delete_resp = await app_client.delete(
            f"/v1/delete_records/oltp.units_of_measure/{created_id}",
            headers=auth_headers,
        )
        assert delete_resp.status_code == 200, delete_resp.text
        assert delete_resp.json()["metadata"]["deleted_count"] == 1
        assert delete_resp.json()["data"]["id"] == created_id
        created_id = None

        # deleting the same id again returns not found
        second_delete = await app_client.delete(
            f"/v1/delete_records/oltp.units_of_measure/{update_body['data']['id']}",
            headers=auth_headers,
        )
        assert second_delete.status_code == 404
    finally:
        if created_id is not None:
            with sync_db_engine.begin() as conn:
                conn.execute(
                    sa.text("DELETE FROM oltp.units_of_measure WHERE id = :record_id"),
                    {"record_id": created_id},
                )


async def test_unique_and_fk_constraint_violations_return_409(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    """Verify real PostgreSQL unique and foreign-key errors map to HTTP 409 Conflict.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
    """
    headers = {**auth_headers, "X-Correlation-ID": "corr-crud-409"}

    # duplicate unique code seeded in units_of_measure.csv
    dup_resp = await app_client.post(
        "/v1/create_records/oltp.units_of_measure",
        headers=headers,
        json={"records": [{"code": "BBL", "description": "Duplicate Barrel"}]},
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["correlation_id"] == "corr-crud-409"

    # deleting a unit referenced by products triggers foreign-key restrict
    fk_resp = await app_client.delete(
        "/v1/delete_records/oltp.units_of_measure/1",
        headers=headers,
    )
    assert fk_resp.status_code == 409
    assert fk_resp.json()["correlation_id"] == "corr-crud-409"


async def test_update_nonexistent_record_returns_404(
    app_client: httpx.AsyncClient,
    auth_headers: dict[str, str],
) -> None:
    """Verify updating an ID that does not exist in PostgreSQL returns HTTP 404.

    Args:
        app_client: In-process async HTTP client for the FastAPI server.
        auth_headers: Bearer authorization headers for an authenticated user.
    """
    resp = await app_client.put(
        "/v1/update_records/oltp.units_of_measure/999999",
        headers=auth_headers,
        json={"record": {"description": "Ghost Unit"}},
    )
    assert resp.status_code == 404
