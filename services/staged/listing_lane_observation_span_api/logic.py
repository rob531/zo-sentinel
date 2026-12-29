"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _iso8601(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def lane_observation_span(db: Session) -> Dict[str, Any]:
    """Summarize observation volume and time span for each listing lane."""
    rows = db.execute(
        select(
            McpListingHistory.lane,
            func.count(McpListingHistory.id),
            func.count(func.distinct(McpListingHistory.server_id)),
            func.min(McpListingHistory.observed_at),
            func.max(McpListingHistory.observed_at),
        )
        .group_by(McpListingHistory.lane)
        .order_by(McpListingHistory.lane)
    ).all()

    lanes = [
        {
            "lane": str(lane or "unknown"),
            "rows": int(row_count),
            "servers": int(server_count),
            "first_observed_at": _iso8601(first_observed_at),
            "last_observed_at": _iso8601(last_observed_at),
        }
        for lane, row_count, server_count, first_observed_at, last_observed_at in rows
    ]

    return {
        "lanes": lanes,
        "total_rows": sum(lane["rows"] for lane in lanes),
    }


listing_lane_observation_span = lane_observation_span


if __name__ == "__main__":
    from datetime import datetime

    from fastapi import Depends, FastAPI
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
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as seed_db:
        seed_db.add_all(
            [
                McpListingHistory(
                    listing_sha256="sha-alpha-1",
                    server_id="server-1",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 1, 8, 0, 0),
                ),
                McpListingHistory(
                    listing_sha256="sha-alpha-2",
                    server_id="server-1",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 2, 8, 0, 0),
                ),
                McpListingHistory(
                    listing_sha256="sha-alpha-3",
                    server_id="server-2",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 2, 9, 0, 0),
                ),
                McpListingHistory(
                    listing_sha256="sha-beta-1",
                    server_id="server-3",
                    lane="beta",
                    observed_at=datetime(2024, 1, 1, 10, 0, 0),
                ),
                McpListingHistory(
                    listing_sha256="sha-beta-2",
                    server_id="server-4",
                    lane="beta",
                    observed_at=datetime(2024, 1, 2, 10, 0, 0),
                ),
            ]
        )
        seed_db.commit()

    test_app = FastAPI()

    def override_get_session():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/listing/lane-observation-span")
    def listing_lane_observation_span_endpoint(db: Session = Depends(get_session)):
        return lane_observation_span(db)

    response = TestClient(test_app).get("/api/listing/lane-observation-span")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 5
    assert len(payload["lanes"]) == 2
    assert all(
        lane["first_observed_at"] <= lane["last_observed_at"]
        for lane in payload["lanes"]
    )

    print("PASS")