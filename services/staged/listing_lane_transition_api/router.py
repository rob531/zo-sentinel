"""HTTP surface for the listing-lane transition API."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_lane_transitions

router = APIRouter(prefix="/api", tags=["listing-lane-transitions"])


class LaneTransitionPoint(BaseModel):
    date: str
    from_lane: Optional[str]
    to_lane: str
    count: int


class TopServer(BaseModel):
    server_id: str
    transitions: int


class ListingLaneTransitionResponse(BaseModel):
    days: int
    lane: Optional[str]
    series: List[LaneTransitionPoint]
    top_servers: List[TopServer]


@router.get(
    "/registry/listing-lane-transitions",
    response_model=ListingLaneTransitionResponse,
)
def get_listing_lane_transitions(
    days: int = Query(default=30, ge=1, le=365),
    lane: Optional[str] = Query(default=None),
    db: Session = Depends(get_session),
) -> ListingLaneTransitionResponse:
    result = listing_lane_transitions(db, days=days, lane=lane)

    if isinstance(result, dict):
        series = result.get("series", [])
        top_servers = result.get("top_servers", [])
    else:
        series, top_servers = result

    return ListingLaneTransitionResponse(
        days=days,
        lane=lane,
        series=series,
        top_servers=top_servers,
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpListingHistory

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with TestSession() as session:
        session.add_all(
            [
                McpListingHistory(
                    listing_sha256="lane-test-1",
                    server_id="server-1",
                    name="Listing 1",
                    registry_source="test",
                    url="https://example.test/1",
                    description="",
                    changed_fields="lane",
                    lane="security",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    listing_sha256="lane-test-2",
                    server_id="server-1",
                    name="Listing 2",
                    registry_source="test",
                    url="https://example.test/2",
                    description="",
                    changed_fields="lane",
                    lane="performance",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    listing_sha256="lane-test-3",
                    server_id="server-2",
                    name="Listing 3",
                    registry_source="test",
                    url="https://example.test/3",
                    description="",
                    changed_fields="lane",
                    lane="security",
                    observed_at=now - timedelta(days=2),
                ),
                McpListingHistory(
                    listing_sha256="lane-test-4",
                    server_id="server-2",
                    name="Listing 4",
                    registry_source="test",
                    url="https://example.test/4",
                    description="",
                    changed_fields="lane",
                    lane="performance",
                    observed_at=now - timedelta(days=2),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    test_app.include_router(router)

    response = TestClient(test_app).get(
        "/api/registry/listing-lane-transitions",
        params={"days": 30},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["series"]
    assert sum(point["count"] for point in payload["series"]) == 4
    assert payload["top_servers"]
    print("PASS")