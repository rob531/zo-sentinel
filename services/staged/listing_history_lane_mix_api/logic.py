"""Listing-history lane mix computation over the real application database."""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


def listing_history_lane_mix(db: Session) -> Dict[str, Any]:
    """Return row, distinct-server, and latest-observation counts by lane."""
    rows = db.execute(
        select(
            McpListingHistory.lane,
            func.count(McpListingHistory.id),
            func.count(func.distinct(McpListingHistory.server_id)),
            func.max(McpListingHistory.observed_at),
        )
        .group_by(McpListingHistory.lane)
    ).all()

    lanes = [
        {
            "lane": lane or "unknown",
            "rows": int(row_count),
            "servers": int(server_count),
            "last_observed": last_observed,
        }
        for lane, row_count, server_count, last_observed in rows
    ]
    lanes.sort(key=lambda item: item["lane"])

    return {"lanes": lanes, "total_lanes": len(lanes)}


def lane_mix(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the listing-history lane mix computation."""
    return listing_history_lane_mix(db)


def __main__() -> None:
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    listing_sha256="lane-a-1",
                    server_id="server-a",
                    lane="lane-a",
                    observed_at=datetime(2025, 1, 1, 10, 0, 0),
                ),
                McpListingHistory(
                    id=2,
                    listing_sha256="lane-a-2",
                    server_id="server-b",
                    lane="lane-a",
                    observed_at=datetime(2025, 1, 2, 10, 0, 0),
                ),
                McpListingHistory(
                    id=3,
                    listing_sha256="lane-b-1",
                    server_id="server-c",
                    lane="lane-b",
                    observed_at=datetime(2025, 1, 3, 10, 0, 0),
                ),
                McpListingHistory(
                    id=4,
                    listing_sha256="unknown-1",
                    server_id="server-b",
                    lane=None,
                    observed_at=datetime(2025, 1, 4, 10, 0, 0),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/listing-history/lane-mix")
    def get_lane_mix(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return listing_history_lane_mix(db)

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    with TestClient(test_app) as client:
        response = client.get("/api/listing-history/lane-mix")

    assert response.status_code == 200
    payload = response.json()
    by_lane = {item["lane"]: item for item in payload["lanes"]}
    assert payload["total_lanes"] == 3
    assert by_lane["lane-a"]["rows"] == 2
    assert by_lane["lane-a"]["servers"] == 2
    assert by_lane["lane-b"]["rows"] == 1
    assert by_lane["lane-b"]["servers"] == 1
    assert by_lane["unknown"]["rows"] == 1
    assert by_lane["unknown"]["servers"] == 1
    assert all(item["last_observed"] is not None for item in payload["lanes"])

    print("PASS")


if __name__ == "__main__":
    __main__()