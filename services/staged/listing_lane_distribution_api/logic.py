"""logic.py -- the service's data/computation layer (one concern, one file).

Read-only lane distribution over the real listing-history model.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def get_lane_distribution(db: Session, days: int = 30) -> List[Dict[str, object]]:
    """Return observation and distinct-server counts grouped by ingestion lane."""
    window_days = min(max(int(days), 1), 365)
    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)

    rows = db.execute(
        select(
            McpListingHistory.lane,
            func.count(McpListingHistory.id).label("observations"),
            func.count(func.distinct(McpListingHistory.server_id)).label(
                "distinct_servers"
            ),
        )
        .where(McpListingHistory.observed_at >= cutoff)
        .group_by(McpListingHistory.lane)
    ).all()

    distribution = [
        {
            "lane": lane or "unknown",
            "observations": int(observations),
            "distinct_servers": int(distinct_servers),
        }
        for lane, observations, distinct_servers in rows
    ]
    distribution.sort(key=lambda row: str(row["lane"]))
    return distribution


def listing_lane_distribution(
    db: Session, days: int = 30
) -> List[Dict[str, object]]:
    """Alias for the lane-distribution computation."""
    return get_lane_distribution(db, days)


def lane_distribution(db: Session, days: int = 30) -> List[Dict[str, object]]:
    """Alias for the lane-distribution computation."""
    return get_lane_distribution(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.metadata.create_all(
        engine, tables=[McpListingHistory.__table__]
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = TestingSessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()

    @test_app.get("/api/listing/lane-distribution")
    def test_lane_distribution(
        days: int = 30, db: Session = Depends(get_session)
    ):
        return {
            "days": days,
            "lanes": get_lane_distribution(db, days),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }

    test_app.dependency_overrides[get_session] = override_get_session

    with TestingSessionLocal() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="sha-a",
                    lane="registry",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-b",
                    listing_sha256="sha-b",
                    lane="registry",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-c",
                    listing_sha256="sha-c",
                    lane="community",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-d",
                    listing_sha256="sha-d",
                    lane=None,
                    observed_at=now - timedelta(days=1),
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get(
        "/api/listing/lane-distribution", params={"days": 30}
    )
    assert response.status_code == 200
    lanes = response.json()["lanes"]
    registry = next(row for row in lanes if row["lane"] == "registry")
    assert registry["observations"] >= 2
    assert any(row["lane"] == "unknown" for row in lanes)
    print("PASS")