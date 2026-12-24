"""logic.py -- the service's data/computation layer (one concern, one file).

Computes listing mutation rates from the authoritative MCP listing-history
model. The router remains responsible for HTTP and response-model concerns.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict, Iterable, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpListingHistory


def _observation_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        return date.fromisoformat(value[:10])
    raise ValueError(f"Unsupported observed_at value: {value!r}")


def _is_content_rewrite(changed_fields: object) -> bool:
    if changed_fields is None:
        return False
    normalized = str(changed_fields).lower()
    return "description" in normalized or "url" in normalized


def listing_history_change_event_rate(db: Session) -> Dict[str, object]:
    """Return daily and per-lane listing mutation metrics."""
    rows = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.name,
            McpListingHistory.registry_source,
            McpListingHistory.url,
            McpListingHistory.description,
            McpListingHistory.changed_fields,
            McpListingHistory.lane,
            McpListingHistory.observed_at,
        )
    ).all()

    daily_events: Dict[date, int] = {}
    daily_servers: Dict[date, Set[str]] = {}
    daily_rewrites: Dict[date, int] = {}
    lane_events: Dict[str, int] = {}
    lane_servers: Dict[str, Set[str]] = {}
    all_servers: Set[str] = set()

    for row in rows:
        observed_date = _observation_date(row.observed_at)
        server_id = str(row.server_id)
        lane = str(row.lane) if row.lane is not None else "unknown"
        rewrite = _is_content_rewrite(row.changed_fields)

        daily_events[observed_date] = daily_events.get(observed_date, 0) + 1
        daily_servers.setdefault(observed_date, set()).add(server_id)
        daily_rewrites[observed_date] = daily_rewrites.get(observed_date, 0) + int(rewrite)

        lane_events[lane] = lane_events.get(lane, 0) + 1
        lane_servers.setdefault(lane, set()).add(server_id)
        all_servers.add(server_id)

    daily = [
        {
            "date": observed_date.isoformat(),
            "events": daily_events[observed_date],
            "servers": len(daily_servers[observed_date]),
            "content_rewrites": daily_rewrites[observed_date],
        }
        for observed_date in sorted(daily_events)
    ]

    by_lane = [
        {
            "lane": lane,
            "events": lane_events[lane],
            "servers": len(lane_servers[lane]),
        }
        for lane in sorted(lane_events)
    ]

    return {
        "days": len(daily),
        "daily": daily,
        "by_lane": by_lane,
        "totals": {
            "events": len(rows),
            "servers": len(all_servers),
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


compute_listing_change_event_rate = listing_history_change_event_rate
compute_listing_history_change_event_rate = listing_history_change_event_rate
listing_change_event_rate = listing_history_change_event_rate
get_listing_change_event_rate = listing_history_change_event_rate


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from pydantic import BaseModel
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base, get_session

    class DailyMetric(BaseModel):
        date: str
        events: int
        servers: int
        content_rewrites: int

    class LaneMetric(BaseModel):
        lane: str
        events: int
        servers: int

    class Totals(BaseModel):
        events: int
        servers: int

    class ListingChangeRateResponse(BaseModel):
        days: int
        daily: list[DailyMetric]
        by_lane: list[LaneMetric]
        totals: Totals
        generated_at: str

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    with test_session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-alpha",
                    name="Alpha",
                    registry_source="official",
                    url="https://example.test/alpha",
                    description="Alpha v1",
                    changed_fields="description,url",
                    lane="search",
                    observed_at=datetime(2025, 1, 1, 12, 0, 0),
                    listing_sha256="alpha-day-one",
                ),
                McpListingHistory(
                    server_id="server-beta",
                    name="Beta",
                    registry_source="community",
                    url="https://example.test/beta",
                    description="Beta v1",
                    changed_fields=None,
                    lane="tools",
                    observed_at=datetime(2025, 1, 1, 13, 0, 0),
                    listing_sha256="beta-day-one",
                ),
                McpListingHistory(
                    server_id="server-alpha",
                    name="Alpha",
                    registry_source="official",
                    url="https://example.test/alpha-new",
                    description="Alpha v1",
                    changed_fields="URL",
                    lane="search",
                    observed_at=datetime(2025, 1, 2, 12, 0, 0),
                    listing_sha256="alpha-day-two",
                ),
                McpListingHistory(
                    server_id="server-beta",
                    name="Beta",
                    registry_source="community",
                    url="https://example.test/beta",
                    description="Beta v2",
                    changed_fields=None,
                    lane="tools",
                    observed_at=datetime(2025, 1, 2, 13, 0, 0),
                    listing_sha256="beta-day-two",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with test_session_factory() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get(
        "/api/registry/listing-change-rate",
        response_model=ListingChangeRateResponse,
    )
    def listing_change_rate_endpoint(db: Session = Depends(get_session)):
        return listing_history_change_event_rate(db)

    with TestClient(test_app) as client:
        response = client.get("/api/registry/listing-change-rate")
        assert response.status_code == 200
        payload = response.json()
        assert payload["days"] == 2
        assert len(payload["daily"]) == 2
        assert any(item["date"] == "2025-01-01" and item["events"] == 2 for item in payload["daily"])
        assert {item["lane"] for item in payload["by_lane"]} == {"search", "tools"}
        assert payload["totals"]["servers"] == 2

    print("PASS")