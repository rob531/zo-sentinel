"""Logic for the MCP listing history lanes API."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _utc_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return None


def _iso_timestamp(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _utc_datetime(value).isoformat() if _utc_datetime(value) else None
    return str(value)


def _changed_field_values(value: Any) -> Set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return {json.dumps(value, sort_keys=True)}
    if isinstance(value, (list, tuple, set)):
        values: Set[str] = set()
        for item in value:
            if isinstance(item, str):
                values.add(item)
            else:
                values.add(json.dumps(item, sort_keys=True))
        return values
    return {str(value)}


def build_listing_history_lanes(db: Session) -> Dict[str, Any]:
    """Aggregate listing history rows by lane and registry source."""
    rows = db.execute(select(McpListingHistory)).scalars().all()

    lanes: Dict[str, Dict[str, Any]] = {}
    registries: Dict[str, int] = {}

    for row in rows:
        lane_name = row.lane or "unknown"
        lane = lanes.setdefault(
            lane_name,
            {
                "lane": lane_name,
                "listings": 0,
                "distinct_servers": set(),
                "distinct_listing_sha256": set(),
                "first_seen": None,
                "last_seen": None,
                "changed_fields": set(),
            },
        )
        lane["listings"] += 1
        if row.server_id is not None:
            lane["distinct_servers"].add(row.server_id)
        if row.listing_sha256 is not None:
            lane["distinct_listing_sha256"].add(row.listing_sha256)

        observed = _utc_datetime(row.observed_at)
        if observed is not None:
            if lane["first_seen"] is None or observed < lane["first_seen"]:
                lane["first_seen"] = observed
            if lane["last_seen"] is None or observed > lane["last_seen"]:
                lane["last_seen"] = observed

        lane["changed_fields"].update(_changed_field_values(row.changed_fields))

        registry_source = row.registry_source or "unknown"
        registries[registry_source] = registries.get(registry_source, 0) + 1

    lane_results: List[Dict[str, Any]] = []
    for lane_name in sorted(lanes):
        lane = lanes[lane_name]
        lane_results.append(
            {
                "lane": lane_name,
                "listings": int(lane["listings"]),
                "distinct_servers": len(lane["distinct_servers"]),
                "distinct_listing_sha256": len(lane["distinct_listing_sha256"]),
                "first_seen": _iso_timestamp(lane["first_seen"]),
                "last_seen": _iso_timestamp(lane["last_seen"]),
                "changed_fields": sorted(lane["changed_fields"]),
            }
        )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_listings": len(rows),
        "lanes": lane_results,
        "registries": [
            {"registry_source": source, "listings": registries[source]}
            for source in sorted(registries)
        ],
    }


if __name__ == "__main__":
    from datetime import datetime as datetime_type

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

    session = SessionLocal()
    session.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="server-a",
                listing_sha256="sha-a-1",
                name="Listing A",
                registry_source="registry-a",
                url="https://registry-a.example/a",
                description="First listing",
                changed_fields="name",
                lane="lane-a",
                observed_at=datetime_type(2024, 1, 1, tzinfo=timezone.utc),
            ),
            McpListingHistory(
                id=2,
                server_id="server-a",
                listing_sha256="sha-a-2",
                name="Listing A updated",
                registry_source="registry-a",
                url="https://registry-a.example/a",
                description="Updated listing",
                changed_fields="description",
                lane="lane-a",
                observed_at=datetime_type(2024, 1, 2, tzinfo=timezone.utc),
            ),
            McpListingHistory(
                id=3,
                server_id="server-b",
                listing_sha256="sha-b-1",
                name="Listing B",
                registry_source="registry-b",
                url="https://registry-b.example/b",
                description="Other listing",
                changed_fields="url",
                lane="lane-b",
                observed_at=datetime_type(2024, 1, 3, tzinfo=timezone.utc),
            ),
        ]
    )
    session.commit()
    session.close()

    test_app = FastAPI()

    @test_app.get("/api/listing-history/lanes")
    def listing_history_lanes(db: Session = Depends(get_session)):
        return build_listing_history_lanes(db)

    def override_session():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    test_app.dependency_overrides[get_session] = override_session

    response = TestClient(test_app).get("/api/listing-history/lanes")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["lanes"]) == 2
    lane_a = next(lane for lane in payload["lanes"] if lane["lane"] == "lane-a")
    assert lane_a["listings"] == 2
    assert lane_a["distinct_servers"] == 1
    print("PASS")
    engine.dispose()