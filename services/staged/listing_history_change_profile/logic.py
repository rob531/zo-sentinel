"""Logic for the listing history change profile service."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def listing_history_change_profile(db: Session) -> Dict[str, object]:
    """Compute observation and change-field statistics from listing history."""
    total_observations = int(
        db.execute(select(func.count()).select_from(McpListingHistory)).scalar_one()
    )
    distinct_servers = int(
        db.execute(
            select(func.count(func.distinct(McpListingHistory.server_id)))
        ).scalar_one()
    )
    distinct_listing_hashes = int(
        db.execute(
            select(func.count(func.distinct(McpListingHistory.listing_sha256)))
        ).scalar_one()
    )

    lane_rows = db.execute(
        select(McpListingHistory.lane, func.count())
        .group_by(McpListingHistory.lane)
    ).all()
    by_lane: List[Dict[str, object]] = [
        {"lane": lane or "unknown", "count": int(count)}
        for lane, count in sorted(lane_rows, key=lambda row: (row[0] or "unknown"))
    ]

    registry_rows = db.execute(
        select(McpListingHistory.registry_source, func.count())
        .group_by(McpListingHistory.registry_source)
    ).all()
    by_registry_source: List[Dict[str, object]] = [
        {"registry_source": source or "unknown", "count": int(count)}
        for source, count in sorted(
            registry_rows, key=lambda row: (row[0] or "unknown")
        )
    ]

    changed_field_values = db.execute(
        select(McpListingHistory.changed_fields)
    ).scalars().all()
    field_counts: Counter[str] = Counter()
    for value in changed_field_values:
        if not value:
            continue
        for field in str(value).split(","):
            field = field.strip()
            if field:
                field_counts[field] += 1

    top_changed_fields = [
        {"field": field, "count": int(count)}
        for field, count in sorted(
            field_counts.items(), key=lambda item: (-item[1], item[0])
        )[:15]
    ]

    cutoff = datetime.utcnow() - timedelta(days=7)
    last_7d_observations = int(
        db.execute(
            select(func.count())
            .select_from(McpListingHistory)
            .where(McpListingHistory.observed_at >= cutoff)
        ).scalar_one()
    )

    return {
        "total_observations": total_observations,
        "distinct_servers": distinct_servers,
        "distinct_listing_hashes": distinct_listing_hashes,
        "by_lane": by_lane,
        "by_registry_source": by_registry_source,
        "top_changed_fields": top_changed_fields,
        "last_7d_observations": last_7d_observations,
    }


def get_listing_history_change_profile(db: Session) -> Dict[str, object]:
    """Compatibility name for the listing history change profile."""
    return listing_history_change_profile(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    that_app = FastAPI()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)
    db = session_factory()

    now = datetime.utcnow()
    db.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="server-1",
                listing_sha256="hash-1",
                name="Example",
                registry_source="registry-1",
                url="https://example.test",
                description="Example listing",
                changed_fields="url,description",
                lane="primary",
                observed_at=now,
            ),
            McpListingHistory(
                id=2,
                server_id="server-2",
                listing_sha256="hash-2",
                name="Other",
                registry_source="registry-2",
                url="https://other.test",
                description="Other listing",
                changed_fields="name",
                lane="secondary",
                observed_at=now,
            ),
            McpListingHistory(
                id=3,
                server_id="server-1",
                listing_sha256="hash-3",
                name="Old",
                registry_source="registry-1",
                url="https://old.test",
                description="Old listing",
                changed_fields="description",
                lane="primary",
                observed_at=now - timedelta(days=10),
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/profile")
    def profile(session: Session = Depends(get_session)):
        return listing_history_change_profile(session)

    response = TestClient(that_app).get("/profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_observations"] == 3
    assert payload["distinct_servers"] == 2
    assert payload["top_changed_fields"]
    assert any(
        item["field"] == "url" and item["count"] == 1
        for item in payload["top_changed_fields"]
    )
    assert payload["last_7d_observations"] == 2
    print("PASS")