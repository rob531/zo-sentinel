"""Compute the scan-recency distribution for the MCP server registry."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BUCKETS = (
    "0-1d",
    "1-3d",
    "3-7d",
    "7-14d",
    "14-30d",
    "30-90d",
    ">90d",
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_days(value: datetime, now: datetime) -> float:
    return max(0.0, (_as_utc(now) - _as_utc(value)).total_seconds() / 86400.0)


def _bucket_for(age_days: float) -> str:
    if age_days < 1:
        return "0-1d"
    if age_days < 3:
        return "1-3d"
    if age_days < 7:
        return "3-7d"
    if age_days < 14:
        return "7-14d"
    if age_days < 30:
        return "14-30d"
    if age_days <= 90:
        return "30-90d"
    return ">90d"


def get_scan_recency(
    db: Session,
    days: int = 30,
    source: Optional[str] = None,
) -> Dict[str, object]:
    """Return the registry scan-recency distribution for the requested window."""
    if not 1 <= days <= 365:
        raise ValueError("days must be between 1 and 365")

    statement = select(
        McpServerRegistry.server_id,
        McpServerRegistry.last_scanned,
    ).order_by(McpServerRegistry.server_id)
    if source is not None:
        statement = statement.where(McpServerRegistry.registry_source == source)

    rows = db.execute(statement).all()
    now = _utc_now()
    counts = {bucket: 0 for bucket in BUCKETS}
    samples: Dict[str, List[str]] = {bucket: [] for bucket in BUCKETS}
    ages: List[float] = []
    never_scanned = 0

    for server_id, last_scanned in rows:
        if last_scanned is None:
            never_scanned += 1
            continue

        age_days = _age_days(last_scanned, now)
        if age_days > days:
            continue

        ages.append(age_days)
        bucket = _bucket_for(age_days)
        counts[bucket] += 1
        if len(samples[bucket]) < 10:
            samples[bucket].append(str(server_id))

    median_days_ago = float(median(ages)) if ages else None
    total = sum(counts.values()) + never_scanned

    return {
        "days": days,
        "source": source,
        "buckets": [
            {
                "bucket": bucket,
                "count": counts[bucket],
                "server_ids_sample": samples[bucket],
            }
            for bucket in BUCKETS
        ],
        "total": total,
        "never_scanned": never_scanned,
        "median_days_ago": median_days_ago,
        "generated_at": _utc_now().isoformat(),
    }


compute_scan_recency = get_scan_recency
get_registry_scan_recency = get_scan_recency


if __name__ == "__main__":
    from datetime import timedelta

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
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    fixtures = [
        ("primary-null", None),
        ("primary-two-days", now - timedelta(days=2)),
        ("primary-forty-days", now - timedelta(days=40)),
        ("primary-hour-one", now - timedelta(hours=1)),
        ("primary-hour-two", now - timedelta(hours=2)),
        ("primary-hour-three", now - timedelta(hours=3)),
        ("secondary-one", now - timedelta(hours=4)),
        ("secondary-two", now - timedelta(days=5)),
    ]

    with SessionLocal() as session:
        for server_id, last_scanned in fixtures:
            registry_source = "primary" if server_id.startswith("primary-") else "secondary"
            session.add(
                McpServerRegistry(
                    server_id=server_id,
                    registry_source=registry_source,
                    last_scanned=last_scanned,
                )
            )
        session.commit()

    test_app = FastAPI()

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/registry/scan-recency")
    def scan_recency(
        days: int = Query(30, ge=1, le=365),
        source: Optional[str] = Query(None),
        db: Session = Depends(get_session),
    ):
        return get_scan_recency(db, days=days, source=source)

    with TestClient(test_app) as client:
        response = client.get(
            "/api/registry/scan-recency",
            params={"days": 365, "source": "primary"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert [bucket["bucket"] for bucket in payload["buckets"]] == list(BUCKETS)
        assert payload["never_scanned"] == 1
        assert payload["total"] == 6

    print("PASS")