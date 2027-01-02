"""HTTP surface for the listing-history changed-fields key inventory API."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import changed_fields_key_inventory

router = APIRouter(
    prefix="/api",
    tags=["listing-history-changed-fields-key-inventory"],
)


class FieldCount(BaseModel):
    field: str
    count: int


class ChangedFieldsKeyInventoryResponse(BaseModel):
    total_rows: int
    with_changes: int
    field_counts: list[FieldCount]
    distinct_servers: int


@router.get(
    "/listing-history/changed-fields-key-inventory",
    response_model=ChangedFieldsKeyInventoryResponse,
)
def get_changed_fields_key_inventory(
    db: Session = Depends(get_session),
) -> ChangedFieldsKeyInventoryResponse:
    inventory = changed_fields_key_inventory(db)
    return ChangedFieldsKeyInventoryResponse(**inventory)


if __name__ == "__main__":
    import os
    import tempfile
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.models import McpListingHistory

    with tempfile.TemporaryDirectory() as temp_dir:
        database_path = os.path.join(temp_dir, "inventory.db")
        engine = create_engine(
            f"sqlite:///{database_path}",
            connect_args={"check_same_thread": False},
        )
        session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
        McpListingHistory.__table__.create(engine)

        with session_factory() as session:
            session.add_all(
                [
                    McpListingHistory(
                        listing_sha256="sha-1",
                        server_id="server-1",
                        name="first",
                        changed_fields="name,description",
                        observed_at=datetime.now(timezone.utc),
                    ),
                    McpListingHistory(
                        listing_sha256="sha-2",
                        server_id="server-1",
                        name="second",
                        changed_fields="description",
                        observed_at=datetime.now(timezone.utc),
                    ),
                    McpListingHistory(
                        listing_sha256="sha-3",
                        server_id="server-2",
                        name="third",
                        changed_fields="url",
                        observed_at=datetime.now(timezone.utc),
                    ),
                    McpListingHistory(
                        listing_sha256="sha-4",
                        server_id="server-3",
                        name="fourth",
                        changed_fields=None,
                        observed_at=datetime.now(timezone.utc),
                    ),
                ]
            )
            session.commit()

        def override_get_session():
            with session_factory() as session:
                yield session

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = override_get_session

        response = TestClient(test_app).get(
            "/api/listing-history/changed-fields-key-inventory"
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 4
        assert payload["with_changes"] == 3
        assert any(
            item["field"] == "description" and item["count"] == 2
            for item in payload["field_counts"]
        )

    print("PASS")