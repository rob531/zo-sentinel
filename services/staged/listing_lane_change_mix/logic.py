"""logic.py -- listing lane-change mix over the real application data layer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def listing_lane_change_mix(db: Session, days: int = 30) -> Dict[str, object]:
    """Summarize recent listing observations grouped by lane."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    rows = db.execute(
        select(
            McpListingHistory.lane,
            McpListingHistory.listing_sha256,
            McpListingHistory.server_id,
            McpListingHistory.changed_fields,
        ).where(McpListingHistory.observed_at >= cutoff)
    ).all()

    lanes: Dict[str, Dict[str, object]] = {}
    for lane, listing_sha256, server_id, changed_fields in rows:
        lane_name = lane or "unknown"
        lane_data = lanes.setdefault(
            lane_name,
            {
                "listings": set(),
                "servers": set(),
                "changed_field_counts": {},
            },
        )
        if listing_sha256:
            lane_data["listings"].add(listing_sha256)
        if server_id:
            lane_data["servers"].add(server_id)
        if changed_fields is not None:
            field = str(changed_fields)
            counts = lane_data["changed_field_counts"]
            counts[field] = int(counts.get(field, 0)) + 1

    result = []
    for lane_name in sorted(lanes):
        lane_data = lanes[lane_name]
        result.append(
            {
                "lane": lane_name,
                "listings": len(lane_data["listings"]),
                "servers": len(lane_data["servers"]),
                "changed_field_counts": dict(lane_data["changed_field_counts"]),
            }
        )

    return {
        "days": days,
        "lanes": result,
        "total_listings": sum(item["listings"] for item in result),
    }


def get_listing_lane_change_mix(db: Session, days: int = 30) -> Dict[str, object]:
    return listing_lane_change_mix(db, days)


def summarize_listing_lane_change_mix(
    db: Session, days: int = 30
) -> Dict[str, object]:
    return listing_lane_change_mix(db, days)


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
    McpListingHistory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/listing-lane-change-mix")
    def listing_lane_change_mix_endpoint(
        days: int = 30, db: Session = Depends(get_session)
    ):
        return listing_lane_change_mix(db, days)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    listing_sha256="listing-alpha-1",
                    server_id="server-1",
                    name="Alpha",
                    registry_source="registry",
                    url="https://example.invalid/alpha",
                    description="Alpha listing",
                    changed_fields="name",
                    lane="alpha",
                    observed_at=now,
                ),
                McpListingHistory(
                    listing_sha256="listing-alpha-2",
                    server_id="server-1",
                    name="Alpha",
                    registry_source="registry",
                    url="https://example.invalid/alpha",
                    description="Alpha listing",
                    changed_fields="description",
                    lane="alpha",
                    observed_at=now,
                ),
                McpListingHistory(
                    listing_sha256="listing-beta-1",
                    server_id="server-2",
                    name="Beta",
                    registry_source="registry",
                    url="https://example.invalid/beta",
                    description="Beta listing",
                    changed_fields="name",
                    lane="beta",
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get(
        "/api/registry/listing-lane-change-mix", params={"days": 30}
    )
    payload = response.json()
    assert response.status_code == 200
    assert len(payload["lanes"]) == 2
    assert payload["lanes"][0]["changed_field_counts"].get("name") == 1
    print("PASS")