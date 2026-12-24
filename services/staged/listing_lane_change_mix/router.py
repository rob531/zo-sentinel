"""HTTP surface for the listing lane-change mix service."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import listing_lane_change_mix

router = APIRouter(prefix="/api/registry", tags=["listing-lane-change-mix"])


class LaneChangeMixEntry(BaseModel):
    lane: str
    listings: int
    servers: int
    changed_field_counts: dict[str, int]


class ListingLaneChangeMixResponse(BaseModel):
    days: int
    lanes: list[LaneChangeMixEntry]
    total_listings: int


@router.get(
    "/listing-lane-change-mix",
    response_model=ListingLaneChangeMixResponse,
)
def get_listing_lane_change_mix(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> ListingLaneChangeMixResponse:
    payload = listing_lane_change_mix(db, days=days)
    return ListingLaneChangeMixResponse(**payload)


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
    McpListingHistory.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        now = datetime.now(timezone.utc)
        test_db.add_all(
            [
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="listing-a",
                    name="Listing A",
                    registry_source="test",
                    url="https://example.test/a",
                    description="First listing",
                    changed_fields="alpha_field",
                    lane="lane-a",
                    observed_at=now,
                ),
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="listing-b",
                    name="Listing B",
                    registry_source="test",
                    url="https://example.test/b",
                    description="Second listing",
                    changed_fields="alpha_field",
                    lane="lane-a",
                    observed_at=now,
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="listing-c",
                    name="Listing C",
                    registry_source="test",
                    url="https://example.test/c",
                    description="Third listing",
                    changed_fields="beta_field",
                    lane="lane-b",
                    observed_at=now,
                ),
            ]
        )
        test_db.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: test_db

        response = TestClient(test_app).get(
            "/api/registry/listing-lane-change-mix",
            params={"days": 30},
        )
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["lanes"]) == 2
        assert payload["total_listings"] == 3
        assert sum(
            count
            for lane in payload["lanes"]
            for count in lane["changed_field_counts"].values()
        ) == 3

    print("PASS")