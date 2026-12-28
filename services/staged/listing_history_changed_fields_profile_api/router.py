"""HTTP surface for the listing-history changed-fields profile service."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import listing_history_changed_fields_profile


router = APIRouter(
    prefix="/api",
    tags=["listing-history-changed-fields-profile"],
)


class ChangedFieldProfile(BaseModel):
    field: str
    count: int
    distinct_servers: int


class ListingHistoryChangedFieldsProfileResponse(BaseModel):
    total_rows: int
    null_or_empty_rows: int
    by_field: list[ChangedFieldProfile]


@router.get(
    "/profile/listing-history-changed-fields",
    response_model=ListingHistoryChangedFieldsProfileResponse,
)
def get_listing_history_changed_fields_profile(
    db: Session = Depends(get_session),
) -> ListingHistoryChangedFieldsProfileResponse:
    profile = listing_history_changed_fields_profile(db)
    return ListingHistoryChangedFieldsProfileResponse(
        total_rows=profile["total_rows"],
        null_or_empty_rows=profile["null_or_empty_rows"],
        by_field=[
            ChangedFieldProfile(
                field=item["field"],
                count=item["count"],
                distinct_servers=item["distinct_servers"],
            )
            for item in profile["by_field"]
        ],
    )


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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpListingHistory(
                    changed_fields="name,url",
                    listing_sha256="listing-name-url",
                    server_id="server-1",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    changed_fields="description",
                    listing_sha256="listing-description",
                    server_id="server-2",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    changed_fields=None,
                    listing_sha256="listing-null",
                    server_id="server-3",
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get(
        "/api/profile/listing-history-changed-fields"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3
    assert payload["null_or_empty_rows"] == 1
    assert next(
        item for item in payload["by_field"] if item["field"] == "name"
    )["count"] == 1
    print("PASS")