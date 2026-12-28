"""Data and computation layer for threat-intel fetch recency."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ThreatIntelRef


router = APIRouter(prefix="/api")


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def compute_fetch_recency(db: Session) -> Dict[str, Any]:
    """Compute fetch-recency buckets and source counts from real references."""
    as_of = datetime.now(timezone.utc)
    rows = db.execute(
        select(ThreatIntelRef.fetched_at, ThreatIntelRef.source)
    ).all()

    bucket_counts = {"d7": 0, "d30": 0, "d90": 0, "older": 0}
    source_counts: Counter[str] = Counter()

    for fetched_at, source in rows:
        age = as_of - _utc(fetched_at)
        if age <= timedelta(days=7):
            bucket_counts["d7"] += 1
        elif age <= timedelta(days=30):
            bucket_counts["d30"] += 1
        elif age <= timedelta(days=90):
            bucket_counts["d90"] += 1
        else:
            bucket_counts["older"] += 1

        source_counts[source or "unknown"] += 1

    by_source = [
        {"source": source, "count": count}
        for source, count in sorted(
            source_counts.items(), key=lambda item: (-item[1], item[0])
        )[:10]
    ]

    return {
        "buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in ("d7", "d30", "d90", "older")
        ],
        "total": len(rows),
        "by_source": by_source,
        "as_of": as_of.isoformat(),
    }


@router.get("/threat-intel/fetch-recency")
def fetch_recency(db: Session = Depends(get_session)) -> Dict[str, Any]:
    return compute_fetch_recency(db)


app = FastAPI(title="Threat Intel Fetch Recency API")
app.include_router(router)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ThreatIntelRef.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc)
    db = SessionLocal()
    db.add_all(
        [
            ThreatIntelRef(
                indicator_type="ip",
                indicator_value="192.0.2.1",
                pulse_id="pulse-1",
                pulse_name="Test Pulse",
                source="otx",
                source_url="https://example.test/pulse-1",
                fetched_at=now - timedelta(days=3),
            ),
            ThreatIntelRef(
                indicator_type="domain",
                indicator_value="example.test",
                pulse_id="pulse-2",
                pulse_name="Test Pulse 2",
                source="otx",
                source_url="https://example.test/pulse-2",
                fetched_at=now - timedelta(days=40),
            ),
            ThreatIntelRef(
                indicator_type="url",
                indicator_value="https://example.test/old",
                pulse_id="pulse-3",
                pulse_name="Test Pulse 3",
                source="other",
                source_url="https://example.test/pulse-3",
                fetched_at=now - timedelta(days=200),
            ),
        ]
    )
    db.commit()
    db.close()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/threat-intel/fetch-recency")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert len(payload["buckets"]) == 4
        assert payload["buckets"][0]["count"] == 1
        assert payload["by_source"]
        assert all(
            payload["by_source"][i]["count"] >= payload["by_source"][i + 1]["count"]
            for i in range(len(payload["by_source"]) - 1)
        )

    print("PASS")