"""logic.py -- listing-history lane and source distribution computation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _cutoff(since_days: Optional[int]) -> Optional[datetime]:
    if since_days is None:
        return None
    if since_days < 0:
        raise ValueError("since_days must be non-negative")
    return (datetime.now(timezone.utc) - timedelta(days=since_days)).replace(tzinfo=None)


def listing_history_lane_distribution(
    db: Session, since_days: Optional[int] = 30
) -> Dict[str, Any]:
    """Return listing-history counts grouped by lane and registry source."""
    cutoff = _cutoff(since_days)

    lane_query = select(
        McpListingHistory.lane,
        func.count(McpListingHistory.id),
        func.count(func.distinct(McpListingHistory.server_id)),
    )
    source_query = select(
        McpListingHistory.registry_source,
        func.count(McpListingHistory.id),
        func.count(func.distinct(McpListingHistory.server_id)),
    )
    total_query = select(func.count(McpListingHistory.id))

    if cutoff is not None:
        lane_query = lane_query.where(McpListingHistory.observed_at >= cutoff)
        source_query = source_query.where(McpListingHistory.observed_at >= cutoff)
        total_query = total_query.where(McpListingHistory.observed_at >= cutoff)

    lane_rows = db.execute(
        lane_query.group_by(McpListingHistory.lane)
    ).all()
    source_rows = db.execute(
        source_query.group_by(McpListingHistory.registry_source)
    ).all()

    lanes = [
        {
            "lane": lane or "unknown",
            "count": int(count),
            "distinct_servers": int(distinct_servers),
        }
        for lane, count, distinct_servers in lane_rows
    ]
    sources = [
        {
            "registry_source": registry_source or "unknown",
            "count": int(count),
            "distinct_servers": int(distinct_servers),
        }
        for registry_source, count, distinct_servers in source_rows
    ]

    total_rows = int(db.execute(total_query).scalar() or 0)
    return {
        "lanes": sorted(lanes, key=lambda item: item["lane"]),
        "sources": sorted(sources, key=lambda item: item["registry_source"]),
        "total_rows": total_rows,
    }


def get_listing_history_lane_distribution(
    db: Session, since_days: Optional[int] = 30
) -> Dict[str, Any]:
    """Compatibility alias for the listing-history distribution computation."""
    return listing_history_lane_distribution(db, since_days)


def lane_distribution(
    db: Session, since_days: Optional[int] = 30
) -> Dict[str, Any]:
    """Compatibility alias for the listing-history distribution computation."""
    return listing_history_lane_distribution(db, since_days)


def __main__() -> None:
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
    McpListingHistory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = SessionLocal()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="server-a",
                listing_sha256="sha-a",
                name="Listing A",
                registry_source="registry-a",
                lane="primary",
                observed_at=now,
            ),
            McpListingHistory(
                id=2,
                server_id="server-b",
                listing_sha256="sha-b",
                name="Listing B",
                registry_source="registry-b",
                lane="primary",
                observed_at=now,
            ),
            McpListingHistory(
                id=3,
                server_id="server-c",
                listing_sha256="sha-c",
                name="Listing C",
                registry_source="registry-a",
                lane="secondary",
                observed_at=now,
            ),
            McpListingHistory(
                id=4,
                server_id="server-d",
                listing_sha256="sha-d",
                name="Listing D",
                registry_source="registry-b",
                lane=None,
                observed_at=now,
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()

    @that_app.get("/api/registry/listing-history/lanes")
    def read_listing_history_distribution(
        session: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return listing_history_lane_distribution(session)

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/registry/listing-history/lanes")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 4
    assert any(
        item["lane"] == "unknown" and item["count"] == 1
        for item in payload["lanes"]
    )
    assert any(
        item["lane"] == "primary" and item["count"] == 2
        for item in payload["lanes"]
    )
    print("PASS")


if __name__ == "__main__":
    __main__()