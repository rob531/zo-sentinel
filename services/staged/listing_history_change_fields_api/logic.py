"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real listing-history records through the application ORM and
summarizes changed-field frequencies over a trailing time window.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def listing_change_field_summary(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return changed-field and lane counts for the trailing ``days`` window."""
    window_days = max(0, int(days))
    cutoff = datetime.now(timezone.utc) - timedelta(days=window_days)

    rows = db.execute(
        select(
            McpListingHistory.changed_fields,
            McpListingHistory.lane,
            func.count(),
        )
        .where(McpListingHistory.observed_at >= cutoff)
        .group_by(McpListingHistory.changed_fields, McpListingHistory.lane)
    ).all()

    field_counts: Dict[str, int] = {}
    lane_counts: Dict[str, int] = {}
    total_events = 0

    for changed_fields, lane, count in rows:
        field = changed_fields if changed_fields is not None else "unknown"
        lane_name = lane if lane is not None else "unknown"
        event_count = int(count)

        field_counts[field] = field_counts.get(field, 0) + event_count
        lane_counts[lane_name] = lane_counts.get(lane_name, 0) + event_count
        total_events += event_count

    return {
        "days": window_days,
        "total_events": total_events,
        "by_field": [
            {"field": field, "count": field_counts[field]}
            for field in sorted(field_counts)
        ],
        "by_lane": [
            {"lane": lane, "count": lane_counts[lane]}
            for lane in sorted(lane_counts)
        ],
    }


# Keep common call names available to thin routers and direct contract tests.
def listing_change_fields(db: Session, days: int = 30) -> Dict[str, Any]:
    return listing_change_field_summary(db, days)


def get_listing_change_fields(db: Session, days: int = 30) -> Dict[str, Any]:
    return listing_change_field_summary(db, days)


def listing_history_change_fields(db: Session, days: int = 30) -> Dict[str, Any]:
    return listing_change_field_summary(db, days)


def get_listing_history_change_fields(db: Session, days: int = 30) -> Dict[str, Any]:
    return listing_change_field_summary(db, days)


def listing_change_field_counts(db: Session, days: int = 30) -> Dict[str, Any]:
    return listing_change_field_summary(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    SessionLocal = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/registry/listing-change-fields")
    def listing_change_fields_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return listing_change_field_summary(db, days)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="sha-a",
                    name="Listing A",
                    registry_source="registry-a",
                    url="https://example.test/a",
                    description="A",
                    changed_fields="description",
                    lane="alpha",
                    observed_at=now,
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="sha-b",
                    name="Listing B",
                    registry_source="registry-a",
                    url="https://example.test/b",
                    description="B",
                    changed_fields="description",
                    lane="alpha",
                    observed_at=now,
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="sha-c",
                    name="Listing C",
                    registry_source="registry-b",
                    url="https://example.test/c",
                    description="C",
                    changed_fields="url",
                    lane="beta",
                    observed_at=now,
                ),
                McpListingHistory(
                    server_id="server-d",
                    listing_sha256="sha-d",
                    name="Listing D",
                    registry_source="registry-b",
                    url="https://example.test/d",
                    description="D",
                    changed_fields="url",
                    lane="beta",
                    observed_at=now,
                ),
            ]
        )
        session.commit()

        result = listing_change_field_summary(session, 30)
        assert result["total_events"] == 4
        assert any(item["field"] == "description" for item in result["by_field"])
        assert any(item["field"] == "url" for item in result["by_field"])

    print("PASS")