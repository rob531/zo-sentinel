"""HTTP surface for the listing-history lane breakdown service."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import listing_history_lane_breakdown

router = APIRouter(
    prefix="/api/listing-history",
    tags=["listing-history"],
)


class ChangedFieldCount(BaseModel):
    field: str
    count: int


class LaneBreakdownItem(BaseModel):
    lane: str
    row_count: int
    distinct_servers: int
    distinct_listing_hashes: int
    last_observed_at: datetime | None
    top_changed_fields: list[ChangedFieldCount]


class LaneBreakdownTotals(BaseModel):
    rows: int
    servers: int
    lanes: int


class ListingHistoryLaneBreakdownResponse(BaseModel):
    lanes: list[LaneBreakdownItem]
    totals: LaneBreakdownTotals


@router.get(
    "/lane-breakdown",
    response_model=ListingHistoryLaneBreakdownResponse,
)
def get_lane_breakdown(
    db: Session = Depends(get_session),
) -> ListingHistoryLaneBreakdownResponse:
    return ListingHistoryLaneBreakdownResponse.model_validate(
        listing_history_lane_breakdown(db)
    )


if __name__ == "__main__":
    from datetime import timezone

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
    test_session_factory = sessionmaker(bind=test_engine, autoflush=False)

    def override_get_session():
        with test_session_factory() as db:
            yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    observed_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with test_session_factory() as db:
        db.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="listing-a",
                    name="Listing A",
                    registry_source="test",
                    url="https://example.test/a",
                    changed_fields="name",
                    lane="alpha",
                    observed_at=observed_at,
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-a",
                    listing_sha256="listing-b",
                    name="Listing B",
                    registry_source="test",
                    url="https://example.test/b",
                    changed_fields=None,
                    lane="alpha",
                    observed_at=observed_at,
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-b",
                    listing_sha256="listing-c",
                    name="Listing C",
                    registry_source="test",
                    url="https://example.test/c",
                    changed_fields="url",
                    lane="beta",
                    observed_at=observed_at,
                ),
            ]
        )
        db.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/listing-history/lane-breakdown")
        assert response.status_code == 200
        payload = response.json()
        alpha = next(item for item in payload["lanes"] if item["lane"] == "alpha")
        assert alpha["row_count"] == 2
        assert alpha["distinct_servers"] == 1
        assert all(item["field"] for item in alpha["top_changed_fields"])
        assert all(item["count"] == 1 for item in alpha["top_changed_fields"])
        assert payload["totals"]["rows"] == 3
        assert payload["totals"]["lanes"] == 2

    print("PASS")