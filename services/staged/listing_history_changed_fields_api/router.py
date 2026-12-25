"""HTTP surface for listing history changed-field distributions."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import changed_fields_distribution

router = APIRouter(
    prefix="/api/registry/listing-history",
    tags=["listing-history"],
)


class ChangedFieldGroup(BaseModel):
    registry_source: str | None
    lane: str | None
    changed_field: str
    count: int
    distinct_servers: int


class ChangedFieldsResponse(BaseModel):
    days: int
    groups: list[ChangedFieldGroup]


@router.get("/changed-fields", response_model=ChangedFieldsResponse)
def get_changed_fields(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> ChangedFieldsResponse:
    result = changed_fields_distribution(db, days)
    groups = result.get("groups", []) if isinstance(result, Mapping) else result
    return ChangedFieldsResponse(days=days, groups=groups)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-1",
                    listing_sha256="sha-1",
                    name="Listing One",
                    registry_source="registry-a",
                    url="https://example.test/one",
                    description="First listing",
                    changed_fields="name",
                    lane="lane-a",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-1",
                    listing_sha256="sha-2",
                    name="Listing Two",
                    registry_source="registry-a",
                    url="https://example.test/two",
                    description="Second listing",
                    changed_fields="name",
                    lane="lane-a",
                    observed_at=now - timedelta(days=2),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-2",
                    listing_sha256="sha-3",
                    name="Listing Three",
                    registry_source="registry-b",
                    url="https://example.test/three",
                    description="Third listing",
                    changed_fields="description",
                    lane="lane-b",
                    observed_at=now - timedelta(days=3),
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: session

        response = TestClient(test_app).get(
            "/api/registry/listing-history/changed-fields?days=30"
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        labels = {group["changed_field"] for group in payload["groups"]}
        assert "name" in labels
        assert "description" in labels
        assert any(
            group["changed_field"] == "name" and group["count"] == 2
            for group in payload["groups"]
        )

    print("PASS")