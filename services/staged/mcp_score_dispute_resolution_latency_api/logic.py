"""logic.py -- resolution latency computation for MCP score disputes."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_LATENCY_BUCKETS = ("0-24h", "24-72h", "72-168h", ">168h")


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed
    return None


def _elapsed_hours(created_at: Any, resolved_at: Any) -> Optional[float]:
    created = _as_datetime(created_at)
    resolved = _as_datetime(resolved_at)
    if created is None or resolved is None:
        return None
    if created.tzinfo is not None and resolved.tzinfo is None:
        resolved = resolved.replace(tzinfo=created.tzinfo)
    elif created.tzinfo is None and resolved.tzinfo is not None:
        created = created.replace(tzinfo=resolved.tzinfo)
    return max(0.0, (resolved - created).total_seconds() / 3600.0)


def _bucket_for(hours: float) -> str:
    if hours <= 24:
        return "0-24h"
    if hours <= 72:
        return "24-72h"
    if hours <= 168:
        return "72-168h"
    return ">168h"


def resolution_latency(db: Session) -> Dict[str, Any]:
    """Return dispute status counts and resolution latency distribution."""
    rows = db.execute(
        select(
            McpScoreDispute.id,
            McpScoreDispute.status,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
    ).all()

    status_counts: Dict[str, int] = {}
    latencies: List[float] = []

    for _id, status, created_at, resolved_at in rows:
        status_name = str(status or "open")
        status_counts[status_name] = status_counts.get(status_name, 0) + 1
        if status_name.lower() == "resolved":
            hours = _elapsed_hours(created_at, resolved_at)
            if hours is not None:
                latencies.append(hours)

    bucket_counts = {bucket: 0 for bucket in _LATENCY_BUCKETS}
    for hours in latencies:
        bucket_counts[_bucket_for(hours)] += 1

    resolved_count = sum(
        count for status, count in status_counts.items() if status.lower() == "resolved"
    )
    open_count = sum(
        count for status, count in status_counts.items() if status.lower() == "open"
    )

    return {
        "status_counts": status_counts,
        "latency_buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in _LATENCY_BUCKETS
        ],
        "median_hours": float(median(latencies)) if latencies else None,
        "resolved_count": resolved_count,
        "open_count": open_count,
    }


get_resolution_latency = resolution_latency
compute_resolution_latency = resolution_latency


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine, checkfirst=True)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with testing_session() as session:
        base = datetime(2025, 1, 1, tzinfo=timezone.utc)
        session.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id=1,
                    status="resolved",
                    reason_category="score_mismatch",
                    explanation="test",
                    proposed_overall_risk=0.5,
                    submitted_by=1,
                    created_at=base,
                    resolved_at=base + timedelta(hours=10),
                ),
                McpScoreDispute(
                    id=2,
                    server_id=1,
                    status="resolved",
                    reason_category="score_mismatch",
                    explanation="test",
                    proposed_overall_risk=0.5,
                    submitted_by=1,
                    created_at=base,
                    resolved_at=base + timedelta(hours=48),
                ),
                McpScoreDispute(
                    id=3,
                    server_id=1,
                    status="resolved",
                    reason_category="score_mismatch",
                    explanation="test",
                    proposed_overall_risk=0.5,
                    submitted_by=1,
                    created_at=base,
                    resolved_at=base + timedelta(hours=100),
                ),
                McpScoreDispute(
                    id=4,
                    server_id=1,
                    status="open",
                    reason_category="score_mismatch",
                    explanation="test",
                    proposed_overall_risk=0.5,
                    submitted_by=1,
                    created_at=base,
                ),
                McpScoreDispute(
                    id=5,
                    server_id=1,
                    status="open",
                    reason_category="score_mismatch",
                    explanation="test",
                    proposed_overall_risk=0.5,
                    submitted_by=1,
                    created_at=base,
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        session = testing_session()
        try:
            yield session
        finally:
            session.close()

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/disputes/resolution-latency")
    def get_disputes_resolution_latency(session: Session = Depends(get_session)):
        return resolution_latency(session)

    from fastapi.testclient import TestClient

    response = TestClient(that_app).get("/api/disputes/resolution-latency")
    payload = response.json()
    assert response.status_code == 200
    assert payload["resolved_count"] == 3
    assert payload["open_count"] == 2
    assert len(payload["latency_buckets"]) == 4
    assert payload["latency_buckets"][0]["count"] == 1
    print("PASS")