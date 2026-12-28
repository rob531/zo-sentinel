"""Data and computation layer for listing lane transition analytics."""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy import bindparam, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _changed_fields_payload(value: Any) -> Any:
    if value is None or isinstance(value, (dict, list)):
        return value
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return value
    return value


def _lane_values(payload: Any) -> Tuple[Optional[str], Optional[str]]:
    payload = _changed_fields_payload(payload)

    if isinstance(payload, list):
        if len(payload) >= 2 and all(isinstance(item, str) for item in payload[:2]):
            return payload[0], payload[1]
        for item in payload:
            source, destination = _lane_values(item)
            if source is not None or destination is not None:
                return source, destination
        return None, None

    if not isinstance(payload, dict):
        return None, None

    source_keys = ("from_lane", "old_lane", "previous_lane", "source_lane", "lane_from")
    destination_keys = ("to_lane", "new_lane", "current_lane", "destination_lane", "lane_to")
    source = next(
        (str(payload[key]) for key in source_keys if payload.get(key) is not None),
        None,
    )
    destination = next(
        (str(payload[key]) for key in destination_keys if payload.get(key) is not None),
        None,
    )

    lane_change = payload.get("lane")
    if isinstance(lane_change, dict):
        nested_source = next(
            (
                str(lane_change[key])
                for key in ("from", "old", "from_lane", "old_lane", "previous")
                if lane_change.get(key) is not None
            ),
            None,
        )
        nested_destination = next(
            (
                str(lane_change[key])
                for key in ("to", "new", "to_lane", "new_lane", "current")
                if lane_change.get(key) is not None
            ),
            None,
        )
        source = source or nested_source
        destination = destination or nested_destination
    elif isinstance(lane_change, list) and len(lane_change) >= 2:
        source = source or (str(lane_change[0]) if lane_change[0] is not None else None)
        destination = destination or (
            str(lane_change[1]) if lane_change[1] is not None else None
        )
    elif isinstance(lane_change, str):
        destination = destination or lane_change

    if source is None and destination is None:
        changes = payload.get("changes")
        if changes is not None:
            source, destination = _lane_values(changes)

    if source is None and destination is None:
        old_value = payload.get("old", payload.get("old_value"))
        new_value = payload.get("new", payload.get("new_value"))
        if old_value is not None or new_value is not None:
            source = str(old_value) if old_value is not None else None
            destination = str(new_value) if new_value is not None else None

    return source, destination


def _transition_lanes(
    changed_fields: Any,
    current_lane: Optional[str],
) -> Tuple[Optional[str], str]:
    source, recorded_destination = _lane_values(changed_fields)
    destination = current_lane or recorded_destination or "unknown"

    if source == destination and recorded_destination is None:
        source = None
    elif source is None and recorded_destination is not None:
        if current_lane and recorded_destination != current_lane:
            source = recorded_destination
        elif not current_lane:
            source = None

    return source, destination


def _date_key(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if value is None:
        return date.today().isoformat()
    return str(value)[:10]


def _day_expression(db: Session) -> Any:
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        return func.date_trunc("day", McpListingHistory.observed_at)
    if dialect == "sqlite":
        return func.date(McpListingHistory.observed_at)
    return func.date_trunc("day", McpListingHistory.observed_at)


def listing_lane_transitions(
    db: Session,
    days: int = 30,
    lane: Optional[str] = None,
) -> Dict[str, Any]:
    """Return daily lane transitions and the most active servers."""
    days = max(1, int(days))
    today = datetime.now(timezone.utc).date()
    start_date = today - timedelta(days=days - 1)
    cutoff = datetime.combine(start_date, time.min)

    statement = select(
        McpListingHistory.id,
        McpListingHistory.server_id,
        McpListingHistory.lane,
        McpListingHistory.changed_fields,
        _day_expression(db).label("transition_date"),
    ).where(
        McpListingHistory.observed_at >= cutoff,
        McpListingHistory.observed_at < datetime.combine(today + timedelta(days=1), time.min),
    )

    if lane is not None:
        lane_parameter = bindparam("lane", value=lane)
        statement = statement.where(
            or_(
                McpListingHistory.lane == lane_parameter,
                McpListingHistory.changed_fields.is_not(None),
            )
        )

    transition_counts: Counter[Tuple[str, Optional[str], str]] = Counter()
    server_counts: Counter[str] = Counter()

    for row in db.execute(statement).all():
        from_lane, to_lane = _transition_lanes(row.changed_fields, row.lane)
        if lane is not None and lane not in (from_lane, to_lane):
            continue

        transition_date = _date_key(row.transition_date)
        transition_counts[(transition_date, from_lane, to_lane)] += 1
        server_counts[str(row.server_id)] += 1

    series = [
        {
            "date": transition_date,
            "from_lane": from_lane,
            "to_lane": to_lane,
            "count": int(count),
        }
        for (transition_date, from_lane, to_lane), count in sorted(
            transition_counts.items(),
            key=lambda item: (item[0][0], item[0][1] or "", item[0][2]),
        )
    ]
    top_servers = [
        {"server_id": server_id, "transitions": int(count)}
        for server_id, count in sorted(
            server_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]

    return {
        "days": days,
        "lane": lane,
        "series": series,
        "top_servers": top_servers,
    }


def compute_listing_lane_transitions(
    db: Session,
    days: int = 30,
    lane: Optional[str] = None,
) -> Dict[str, Any]:
    """Compatibility wrapper for the transition computation."""
    return listing_lane_transitions(db, days=days, lane=lane)


def listing_lane_transition_series(
    db: Session,
    days: int = 30,
    lane: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return only the daily transition series."""
    return listing_lane_transitions(db, days=days, lane=lane)["series"]


def top_servers_by_transition_count(
    db: Session,
    days: int = 30,
    lane: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Return servers ordered by transition count."""
    return listing_lane_transitions(db, days=days, lane=lane)["top_servers"]


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    seed_rows = [
        McpListingHistory(
            id=1,
            server_id="server-a",
            listing_sha256="sha-1",
            lane="alpha",
            changed_fields=json.dumps({"lane": {"from": "beta", "to": "alpha"}}),
            observed_at=now - timedelta(days=1),
        ),
        McpListingHistory(
            id=2,
            server_id="server-a",
            listing_sha256="sha-2",
            lane="beta",
            changed_fields=json.dumps({"lane": {"from": "alpha", "to": "beta"}}),
            observed_at=now - timedelta(days=1),
        ),
        McpListingHistory(
            id=3,
            server_id="server-b",
            listing_sha256="sha-3",
            lane="alpha",
            changed_fields=json.dumps({"lane": {"from": "beta", "to": "alpha"}}),
            observed_at=now,
        ),
        McpListingHistory(
            id=4,
            server_id="server-b",
            listing_sha256="sha-4",
            lane="beta",
            changed_fields=json.dumps({"lane": {"from": "alpha", "to": "beta"}}),
            observed_at=now,
        ),
    ]
    with TestSession() as test_db:
        test_db.add_all(seed_rows)
        test_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/registry/listing-lane-transitions")
    def test_endpoint(
        days: int = 30,
        lane: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return listing_lane_transitions(db, days=days, lane=lane)

    def override_session() -> Iterable[Session]:
        with TestSession() as test_db:
            yield test_db

    test_app.dependency_overrides[get_session] = override_session
    response = TestClient(test_app).get("/api/registry/listing-lane-transitions?days=30")
    payload = response.json()
    assert response.status_code == 200
    assert payload["series"]
    assert sum(item["count"] for item in payload["series"]) == len(seed_rows)
    assert payload["top_servers"]
    print("PASS")