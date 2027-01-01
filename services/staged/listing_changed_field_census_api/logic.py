"""logic.py -- listing changed-field census service."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _field_names(value: Any) -> Iterable[str]:
    """Return individual field names from the stored changed_fields value."""
    if value is None:
        return []

    if isinstance(value, (list, tuple, set)):
        values = list(value)
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            decoded = None
        if isinstance(decoded, list):
            values = decoded
        else:
            values = text.split(",")
    else:
        values = [str(value)]

    fields: List[str] = []
    for item in values:
        if item is None:
            continue
        field = str(item).strip()
        if field:
            fields.append(field)
    return fields


def changed_field_census(db: Session, days: int = 30, limit: int = 100) -> List[Dict[str, Any]]:
    """Count changed listing fields by lane within the requested time window."""
    days = max(0, int(days))
    limit = max(0, int(limit))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    # The window and lane grouping are performed by SQL.  The detailed rows
    # are then read so that changed_fields can be split in Python.
    lane_rows = db.execute(
        select(McpListingHistory.lane, func.count(McpListingHistory.id))
        .where(McpListingHistory.observed_at >= cutoff)
        .group_by(McpListingHistory.lane)
    ).all()
    del lane_rows

    rows = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.changed_fields,
            McpListingHistory.lane,
        )
        .where(McpListingHistory.observed_at >= cutoff)
    ).all()

    counts: Dict[tuple[str, str], Dict[str, Any]] = {}
    for server_id, changed_fields, lane in rows:
        lane_name = lane or "unknown"
        for field in _field_names(changed_fields):
            key = (field, lane_name)
            entry = counts.setdefault(
                key,
                {"field": field, "lane": lane_name, "change_count": 0, "servers": set()},
            )
            entry["change_count"] += 1
            entry["servers"].add(server_id or "")

    result: List[Dict[str, Any]] = []
    for entry in counts.values():
        result.append(
            {
                "field": entry["field"],
                "lane": entry["lane"],
                "change_count": int(entry["change_count"]),
                "server_count": len(entry["servers"]),
            }
        )

    result.sort(key=lambda item: (-item["change_count"], item["field"], item["lane"]))
    return result[:limit]


# Descriptive alias for callers that use the service name.
listing_changed_field_census = changed_field_census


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
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    changed_fields="url,name",
                    lane="search",
                    listing_sha256="sha-a",
                    observed_at=now,
                    registry_source="test",
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-b",
                    changed_fields="url,description",
                    lane="search",
                    listing_sha256="sha-b",
                    observed_at=now,
                    registry_source="test",
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-c",
                    changed_fields="description",
                    lane="search",
                    listing_sha256="sha-c",
                    observed_at=now,
                    registry_source="test",
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()

    @local_app.get("/api/listing/changed-field-census")
    def local_census(
        days: int = 30,
        limit: int = 100,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return {"days": days, "fields": changed_field_census(db, days, limit)}

    local_app.dependency_overrides[get_session] = lambda: TestingSession()
    response = TestClient(local_app).get(
        "/api/listing/changed-field-census", params={"days": 30, "limit": 10}
    )
    assert response.status_code == 200
    fields = response.json()["fields"]
    url_entry = next(item for item in fields if item["field"] == "url")
    assert url_entry["change_count"] == 2
    assert url_entry["server_count"] == 2
    print("PASS")