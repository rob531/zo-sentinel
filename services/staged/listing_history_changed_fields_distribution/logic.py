"""logic.py -- the service's data/computation layer for changed-field distribution."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


_FIELD_SEPARATOR = re.compile(r"[,|\s]+")


class FieldCount(BaseModel):
    field: str
    count: int


class LaneCount(BaseModel):
    lane: str
    changed_rows: int
    servers: int


class MutatedServer(BaseModel):
    server_id: str
    change_events: int
    fields: List[str]


class DistributionResponse(BaseModel):
    days: int
    lane: Optional[str]
    total_rows: int
    distinct_fields: int
    field_counts: List[FieldCount]
    lane_counts: List[LaneCount]
    top_mutated_servers: List[MutatedServer]


def parse_changed_fields(raw: str) -> List[str]:
    """Split a changed_fields blob into individual field names."""
    if not raw:
        return []
    return [part for part in _FIELD_SEPARATOR.split(raw.strip()) if part]


def _value(row: Any, name: str, index: int) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    try:
        return getattr(row, name)
    except AttributeError:
        try:
            return row[index]
        except (IndexError, KeyError, TypeError):
            return None


def build_distribution(rows: Iterable[Any]) -> Dict[str, Any]:
    """Build the distribution payload from listing-history rows."""
    field_counts: Counter[str] = Counter()
    lane_changed_rows: Counter[str] = Counter()
    lane_servers: Dict[str, set[str]] = defaultdict(set)
    server_events: Counter[str] = Counter()
    server_fields: Dict[str, set[str]] = defaultdict(set)

    total_rows = 0
    for row in rows:
        total_rows += 1
        raw_fields = _value(row, "changed_fields", 2)
        fields = parse_changed_fields(raw_fields or "")
        if not fields:
            continue

        field_counts.update(fields)
        lane = _value(row, "lane", 3) or "unknown"
        lane_changed_rows[lane] += 1
        lane_servers[lane].add(str(_value(row, "server_id", 1) or "unknown"))

        server_id = str(_value(row, "server_id", 1) or "unknown")
        server_events[server_id] += 1
        server_fields[server_id].update(fields)

    ordered_fields = sorted(field_counts.items(), key=lambda item: (-item[1], item[0]))
    ordered_lanes = sorted(
        lane_changed_rows,
        key=lambda lane: (-lane_changed_rows[lane], lane),
    )
    ordered_servers = sorted(
        server_events,
        key=lambda server_id: (-server_events[server_id], server_id),
    )[:20]

    return {
        "total_rows": total_rows,
        "distinct_fields": len(field_counts),
        "field_counts": [
            {"field": field, "count": count} for field, count in ordered_fields
        ],
        "lane_counts": [
            {
                "lane": lane,
                "changed_rows": lane_changed_rows[lane],
                "servers": len(lane_servers[lane]),
            }
            for lane in ordered_lanes
        ],
        "top_mutated_servers": [
            {
                "server_id": server_id,
                "change_events": server_events[server_id],
                "fields": sorted(server_fields[server_id]),
            }
            for server_id in ordered_servers
        ],
    }


def get_changed_fields_distribution(
    db: Session,
    days: int = 30,
    lane: Optional[str] = None,
) -> Dict[str, Any]:
    """Read the real listing history and compute its changed-field distribution."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    statement = select(
        McpListingHistory.server_id,
        McpListingHistory.changed_fields,
        McpListingHistory.lane,
    ).where(McpListingHistory.observed_at >= cutoff)

    if lane is not None and lane != "":
        statement = statement.where(McpListingHistory.lane == lane)

    rows = db.execute(statement).all()
    distribution = build_distribution(rows)
    distribution.update({"days": days, "lane": lane})
    return distribution


def compute_distribution(
    db: Session,
    days: int = 30,
    lane: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility alias for the windowed distribution computation."""
    return get_changed_fields_distribution(db, days=days, lane=lane)


def distribution_response(
    days: int = 30,
    lane: Optional[str] = None,
    distribution: Optional[Dict[str, Any]] = None,
) -> DistributionResponse:
    """Create the pydantic response used by the router."""
    if distribution is None:
        distribution = {
            "total_rows": 0,
            "distinct_fields": 0,
            "field_counts": [],
            "lane_counts": [],
            "top_mutated_servers": [],
        }
    return DistributionResponse(
        days=days,
        lane=lane,
        total_rows=distribution["total_rows"],
        distinct_fields=distribution["distinct_fields"],
        field_counts=distribution["field_counts"],
        lane_counts=distribution["lane_counts"],
        top_mutated_servers=distribution["top_mutated_servers"],
    )


if __name__ == "__main__":
    from fastapi import Depends, FastAPI, Query
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()

    @test_app.get("/api/listing/changed-fields-distribution")
    def changed_fields_distribution(
        days: int = Query(30, ge=1),
        lane: Optional[str] = Query(None),
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_changed_fields_distribution(db, days=days, lane=lane)

    test_app.dependency_overrides[get_session] = override_get_session

    session = TestingSession()
    session.add_all(
        [
            McpListingHistory(
                listing_sha256="listing-a",
                server_id="server-a",
                changed_fields="description,name",
                lane="alpha",
            ),
            McpListingHistory(
                listing_sha256="listing-b",
                server_id="server-a",
                changed_fields="description,url",
                lane="alpha",
            ),
            McpListingHistory(
                listing_sha256="listing-c",
                server_id="server-b",
                changed_fields="name|url",
                lane="beta",
            ),
        ]
    )
    session.commit()
    session.close()

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get(
        "/api/listing/changed-fields-distribution",
        params={"days": 30},
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_rows"] == 3
    assert any(
        item["field"] == "description" and item["count"] >= 2
        for item in payload["field_counts"]
    )
    assert len(payload["lane_counts"]) == 2
    print("PASS")