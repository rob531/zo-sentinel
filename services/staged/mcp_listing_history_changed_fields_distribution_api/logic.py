"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real application database through the SQLAlchemy session and
computes the distribution of listing-history changed-field tokens.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def changed_fields_distribution(db: Session) -> Dict[str, object]:
    """Return changed-field token frequencies and row counts grouped by lane."""
    rows = db.execute(
        select(McpListingHistory.changed_fields, McpListingHistory.lane)
    ).all()

    field_counts: Dict[str, int] = {}
    lane_counts: Dict[str, int] = {}

    for changed_fields, lane in rows:
        lane_name = lane or "unknown"
        lane_counts[lane_name] = lane_counts.get(lane_name, 0) + 1

        if not changed_fields:
            continue

        for token in changed_fields.split(","):
            field = token.strip().lower()
            if field:
                field_counts[field] = field_counts.get(field, 0) + 1

    distinct_fields: List[Dict[str, object]] = [
        {"field": field, "count": count}
        for field, count in sorted(
            field_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    by_lane: List[Dict[str, object]] = [
        {"lane": lane, "count": count}
        for lane, count in sorted(
            lane_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    return {
        "total_rows": len(rows),
        "distinct_fields": distinct_fields,
        "by_lane": by_lane,
    }


get_changed_fields_distribution = changed_fields_distribution
compute_changed_fields_distribution = changed_fields_distribution


if __name__ == "__main__":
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

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-1",
                    listing_sha256="sha-1",
                    name="Example MCP",
                    registry_source="registry",
                    url="https://example.test/mcp",
                    description="Example listing",
                    changed_fields="name,url",
                    lane="public",
                    observed_at=now,
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-2",
                    listing_sha256="sha-2",
                    name="Second MCP",
                    registry_source="registry",
                    url="https://second.test/mcp",
                    description="Second listing",
                    changed_fields="description",
                    lane="public",
                    observed_at=now,
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-3",
                    listing_sha256="sha-3",
                    name="Third MCP",
                    registry_source="registry",
                    url="https://third.test/mcp",
                    description="Third listing",
                    changed_fields="name",
                    lane="public",
                    observed_at=now,
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-4",
                    listing_sha256="sha-4",
                    name="Fourth MCP",
                    registry_source="registry",
                    url="https://fourth.test/mcp",
                    description="Fourth listing",
                    changed_fields="",
                    lane="public",
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/listing-history/changed-fields-distribution")
    def distribution(session: Session = Depends(get_session)):
        return changed_fields_distribution(session)

    client = TestClient(that_app)
    response = client.get("/api/listing-history/changed-fields-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 4
    fields = {item["field"]: item["count"] for item in payload["distinct_fields"]}
    assert fields["name"] == 2
    assert fields["url"] == 1
    assert "" not in fields
    print("PASS")