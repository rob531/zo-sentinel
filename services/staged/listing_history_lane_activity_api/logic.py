from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import bindparam, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _window_days(days: int) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 30
    return max(1, min(365, value))


def listing_history_lane_activity(db: Session, days: int = 30) -> Dict:
    """Report listing changes and affected servers grouped by harvest lane."""
    window = _window_days(days)
    cutoff = datetime.now(timezone.utc) - timedelta(days=window)

    rows = db.execute(
        select(
            McpListingHistory.lane,
            McpListingHistory.server_id,
            McpListingHistory.changed_fields,
        ).where(
            McpListingHistory.observed_at >= bindparam("cutoff", value=cutoff)
        )
    ).all()

    total_changes = len(rows)
    all_servers = set()
    lane_counts: Dict[str, int] = {}
    lane_servers: Dict[str, set] = {}
    field_counts: Dict[str, int] = {}

    for lane, server_id, changed_fields in rows:
        lane_name = str(lane).strip() if lane is not None else "unknown"
        lane_counts[lane_name] = lane_counts.get(lane_name, 0) + 1

        if server_id is not None:
            all_servers.add(server_id)
            lane_servers.setdefault(lane_name, set()).add(server_id)

        if changed_fields:
            for field in str(changed_fields).split(","):
                field_name = field.strip()
                if field_name:
                    field_counts[field_name] = field_counts.get(field_name, 0) + 1

    by_lane: List[Dict] = [
        {
            "lane": lane,
            "changes": lane_counts[lane],
            "servers": len(lane_servers.get(lane, set())),
        }
        for lane in sorted(lane_counts)
    ]
    by_changed_field: List[Dict] = [
        {"field": field, "changes": field_counts[field]}
        for field in sorted(field_counts)
    ]

    return {
        "days": window,
        "total_changes": total_changes,
        "distinct_servers": len(all_servers),
        "by_lane": by_lane,
        "by_changed_field": by_changed_field,
    }


def lane_activity(db: Session, days: int = 30) -> Dict:
    return listing_history_lane_activity(db, days)


def get_lane_activity(db: Session, days: int = 30) -> Dict:
    return listing_history_lane_activity(db, days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-1",
                    listing_sha256="sha-1",
                    name="Server One",
                    registry_source="registry",
                    url="https://example.test/one",
                    description="first listing",
                    changed_fields="name,description",
                    lane="lane-a",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-1",
                    listing_sha256="sha-2",
                    name="Server One",
                    registry_source="registry",
                    url="https://example.test/one",
                    description="second listing",
                    changed_fields="url",
                    lane="lane-a",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-2",
                    listing_sha256="sha-3",
                    name="Server Two",
                    registry_source="registry",
                    url="https://example.test/two",
                    description="third listing",
                    changed_fields="name, url",
                    lane="lane-b",
                    observed_at=now - timedelta(days=2),
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-2",
                    listing_sha256="sha-4",
                    name="Server Two",
                    registry_source="registry",
                    url="https://example.test/two",
                    description="fourth listing",
                    changed_fields="description",
                    lane="lane-b",
                    observed_at=now - timedelta(days=2),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/listing-history/lane-activity")
    def read_lane_activity(
        days: int = Query(default=30),
        db: Session = Depends(get_session),
    ):
        return listing_history_lane_activity(db, days)

    with TestClient(test_app) as client:
        response = client.get(
            "/api/listing-history/lane-activity",
            params={"days": 30},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["days"] == 30
        assert payload["total_changes"] == 4
        assert len(payload["by_lane"]) == 2
        assert payload["distinct_servers"] >= 1

    print("PASS")