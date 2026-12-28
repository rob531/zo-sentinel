"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_BUCKETS = ("24h", "7d", "30d", "older")


def _as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime for comparisons."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _bucket_for(age_seconds: float) -> str:
    if age_seconds < 24 * 60 * 60:
        return "24h"
    if age_seconds < 7 * 24 * 60 * 60:
        return "7d"
    if age_seconds < 30 * 24 * 60 * 60:
        return "30d"
    return "older"


def compute_open_dispute_ageing(conn: Session) -> Dict[str, object]:
    """Compute age buckets for currently open analyst score disputes."""
    rows = list(
        conn.execute(
            select(McpScoreDispute).where(McpScoreDispute.status == "open")
        ).scalars()
    )

    now = datetime.now(timezone.utc)
    counts: Dict[str, int] = {bucket: 0 for bucket in _BUCKETS}
    ages: List[float] = []
    oldest: datetime | None = None

    for row in rows:
        if row.created_at is None:
            continue
        created_at = _as_utc(row.created_at)
        age_seconds = max(0.0, (now - created_at).total_seconds())
        counts[_bucket_for(age_seconds)] += 1
        ages.append(age_seconds / (24 * 60 * 60))
        if oldest is None or created_at < oldest:
            oldest = created_at

    return {
        "open_total": len(ages),
        "buckets": [
            {"bucket": bucket, "count": counts[bucket]}
            for bucket in _BUCKETS
        ],
        "oldest_open_created_at": oldest.isoformat() if oldest is not None else "",
        "median_open_age_days": float(median(ages)) if ages else 0.0,
    }


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    local_app = FastAPI()

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/disputes/open-ageing")
    def open_ageing(conn=__import__("fastapi").Depends(get_session)):
        return compute_open_dispute_ageing(conn)

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add_all(
            [
                McpScoreDispute(
                    server_id="server-open-recent",
                    status="open",
                    proposed_overall_risk="high",
                    reason_category="false_positive",
                    explanation="Recent dispute",
                    submitted_by="tester",
                    created_at=now.replace(microsecond=0) - __import__("datetime").timedelta(hours=2),
                ),
                McpScoreDispute(
                    server_id="server-open-old",
                    status="open",
                    proposed_overall_risk="low",
                    reason_category="incorrect_score",
                    explanation="Old dispute",
                    submitted_by="tester",
                    created_at=now.replace(microsecond=0) - __import__("datetime").timedelta(days=45),
                ),
                McpScoreDispute(
                    server_id="server-resolved",
                    status="resolved",
                    proposed_overall_risk="medium",
                    reason_category="other",
                    explanation="Resolved dispute",
                    submitted_by="tester",
                    created_at=now.replace(microsecond=0) - __import__("datetime").timedelta(days=60),
                    resolved_at=now,
                ),
            ]
        )
        session.commit()

    with TestClient(local_app) as client:
        response = client.get("/api/disputes/open-ageing")
        assert response.status_code == 200
        payload = response.json()
        assert payload["open_total"] == 2
        counts = {item["bucket"]: item["count"] for item in payload["buckets"]}
        assert counts["24h"] == 1
        assert counts["older"] == 1
        assert payload["median_open_age_days"] >= 22.5

    print("PASS")


if __name__ == "__main__":
    _self_test()