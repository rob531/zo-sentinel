"""logic.py -- listing change taxonomy computation over the real app data layer."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _timestamp_key(value: datetime | None) -> float:
    if value is None:
        return float("-inf")
    return _as_utc(value).timestamp()


def _format_timestamp(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat()


def listing_change_field_taxonomy(db: Session, days: int = 30) -> Dict[str, Any]:
    """Build a taxonomy of fields changed in listing observations."""
    if not 1 <= days <= 365:
        raise ValueError("days must be between 1 and 365")

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(select(McpListingHistory)).scalars().all()

    field_counts: Counter[str] = Counter()
    lane_counts: Counter[str] = Counter()
    server_changes: Counter[str] = Counter()
    server_last_changed: Dict[str, datetime] = {}

    total_observations = 0
    total_changes = 0
    servers_changed: set[str] = set()

    for row in rows:
        observed_at = row.observed_at
        if observed_at is None or _as_utc(observed_at) < cutoff:
            continue

        total_observations += 1
        raw_fields = row.changed_fields or ""
        fields = [
            field.strip().lower()
            for field in str(raw_fields).split(",")
            if field.strip()
        ]
        if not fields:
            continue

        total_changes += 1
        field_counts.update(fields)

        lane = str(row.lane).strip() if row.lane is not None else ""
        lane_counts[lane or "unknown"] += 1

        server_id = str(row.server_id)
        servers_changed.add(server_id)
        server_changes[server_id] += 1

        previous = server_last_changed.get(server_id)
        if previous is None or _timestamp_key(observed_at) > _timestamp_key(previous):
            server_last_changed[server_id] = observed_at

    by_field = [
        {
            "field": field,
            "count": count,
            "pct": round((count / total_changes) * 100, 2) if total_changes else 0.0,
        }
        for field, count in sorted(field_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    by_lane = [
        {"lane": lane, "count": count}
        for lane, count in sorted(lane_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    top_churn_servers = [
        {
            "server_id": server_id,
            "changes": server_changes[server_id],
            "last_changed_at": _format_timestamp(server_last_changed.get(server_id)),
        }
        for server_id in sorted(
            server_changes,
            key=lambda server_id: (-server_changes[server_id], server_id),
        )
    ]

    unchanged = total_observations - total_changes
    unchanged_ratio_pct = (
        round((unchanged / total_observations) * 100, 2)
        if total_observations
        else 100.0
    )

    return {
        "days": days,
        "total_changes": total_changes,
        "servers_changed": len(servers_changed),
        "by_field": by_field,
        "by_lane": by_lane,
        "top_churn_servers": top_churn_servers,
        "unchanged_ratio_pct": unchanged_ratio_pct,
    }


build_listing_change_taxonomy = listing_change_field_taxonomy
compute_listing_change_taxonomy = listing_change_field_taxonomy


def _self_test() -> None:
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
    McpListingHistory.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="sha-a",
                    changed_fields="description,url",
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="sha-b",
                    changed_fields="description,url",
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="sha-c",
                    changed_fields="name",
                ),
                McpListingHistory(
                    server_id="server-d",
                    listing_sha256="sha-d",
                    changed_fields=None,
                ),
                McpListingHistory(
                    server_id="server-e",
                    listing_sha256="sha-e",
                    changed_fields=None,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/registry/listing-change-taxonomy")
    def endpoint(
        days: int = Query(default=30, ge=1, le=365),
        db: Session = Depends(get_session),
    ):
        return listing_change_field_taxonomy(db, days)

    with TestClient(local_app) as client:
        response = client.get("/api/registry/listing-change-taxonomy?days=30")
        assert response.status_code == 200
        payload = response.json()
        field_counts = {item["field"]: item["count"] for item in payload["by_field"]}
        assert field_counts["description"] == 2
        assert field_counts["url"] == 2
        assert payload["total_changes"] == 3
        assert payload["servers_changed"] == 3

    print("PASS")


if __name__ == "__main__":
    _self_test()