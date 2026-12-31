"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def lane_churn(db: Session, days: int) -> Dict[str, object]:
    """Return listing, server, and changed-field activity grouped by lane."""
    if days < 0:
        raise ValueError("days must be non-negative")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(
            McpListingHistory.lane,
            McpListingHistory.server_id,
            McpListingHistory.changed_fields,
        ).where(McpListingHistory.observed_at >= cutoff)
    ).all()

    grouped: Dict[str, Dict[str, object]] = {}
    for lane, server_id, changed_fields in rows:
        lane_name = lane or "unknown"
        entry = grouped.setdefault(
            lane_name,
            {"listings": 0, "servers": set(), "changed_lengths": []},
        )
        entry["listings"] = int(entry["listings"]) + 1
        if server_id is not None:
            entry["servers"].add(server_id)
        if changed_fields is not None:
            entry["changed_lengths"].append(len(changed_fields))

    lanes: List[Dict[str, object]] = []
    for lane_name in sorted(grouped):
        entry = grouped[lane_name]
        lengths = entry["changed_lengths"]
        lanes.append(
            {
                "lane": lane_name,
                "listings": int(entry["listings"]),
                "servers": len(entry["servers"]),
                "avg_changed_fields": float(median(lengths)) if lengths else 0.0,
            }
        )

    return {"days": days, "lanes": lanes}


def listing_history_lane_churn(db: Session, days: int) -> Dict[str, object]:
    """Alias for the lane-churn computation used by the API router."""
    return lane_churn(db, days)


if __name__ == "__main__":
    from fastapi import FastAPI, Query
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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    seeded = SessionLocal()
    now = datetime.now(timezone.utc)
    seeded.add_all(
        [
            McpListingHistory(
                listing_sha256="listing-1",
                server_id="server-1",
                name="listing one",
                registry_source="registry",
                url="https://example.com/one",
                description="one",
                changed_fields="name",
                lane="registry",
                observed_at=now - timedelta(days=1),
            ),
            McpListingHistory(
                listing_sha256="listing-2",
                server_id="server-2",
                name="listing two",
                registry_source="registry",
                url="https://example.com/two",
                description="two",
                changed_fields="name,description",
                lane="registry",
                observed_at=now - timedelta(days=1),
            ),
            McpListingHistory(
                listing_sha256="listing-3",
                server_id="server-3",
                name="listing three",
                registry_source="direct",
                url="https://example.com/three",
                description="three",
                changed_fields="url",
                lane="direct",
                observed_at=now - timedelta(days=0),
            ),
        ]
    )
    seeded.commit()
    seeded.close()

    def override_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_session

    @that_app.get("/api/listing-history/lane-churn")
    def lane_churn_endpoint(days: int = Query(30)):
        with SessionLocal() as session:
            return lane_churn(session, days)

    response = TestClient(that_app).get(
        "/api/listing-history/lane-churn", params={"days": 2}
    )
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["lanes"]) == 2
    assert any(
        item["lane"] == "registry" and item["listings"] == 2
        for item in payload["lanes"]
    )
    print("PASS")