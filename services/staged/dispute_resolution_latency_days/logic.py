"""logic.py -- the service's data/computation layer (one concern, one file).

The computation uses the real application database and keeps the router
layer free of query and percentile logic.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median, quantiles
from typing import Any, Dict, Iterable, List

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


BUCKETS = (
    "same-day",
    "1-3d",
    "4-7d",
    "8-30d",
    "31-90d",
    "90d+",
)


def _elapsed_days(created_at: datetime, resolved_at: datetime) -> float:
    """Return elapsed wall-clock days, clamped at zero."""
    return max(0.0, (resolved_at - created_at).total_seconds() / 86400.0)


def _bucket_for_days(days: float) -> str:
    whole_days = int(days)
    if whole_days == 0:
        return "same-day"
    if whole_days <= 3:
        return "1-3d"
    if whole_days <= 7:
        return "4-7d"
    if whole_days <= 30:
        return "8-30d"
    if whole_days <= 90:
        return "31-90d"
    return "90d+"


def _p90(values: Iterable[float]) -> float:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return ordered[0]
    return float(quantiles(ordered, n=100, method="inclusive")[89])


def dispute_resolution_latency_days(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compute resolved-dispute latency distribution and summary statistics."""
    rows = db.execute(
        select(
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
            McpScoreDispute.reason_category,
        ).where(
            McpScoreDispute.status == "resolved",
            McpScoreDispute.resolved_at.is_not(None),
        )
    ).all()

    latencies: List[float] = []
    reasons: Dict[str, List[float]] = {}

    for created_at, resolved_at, reason_category in rows:
        if created_at is None or resolved_at is None:
            continue
        elapsed = _elapsed_days(created_at, resolved_at)
        latencies.append(elapsed)
        reasons.setdefault(reason_category or "unknown", []).append(elapsed)

    bucket_counts = {bucket: 0 for bucket in BUCKETS}
    for latency in latencies:
        bucket_counts[_bucket_for_days(latency)] += 1

    by_reason = [
        {
            "reason_category": reason_category,
            "count": len(reason_latencies),
            "median_days": float(median(reason_latencies)),
        }
        for reason_category, reason_latencies in sorted(reasons.items())
    ]

    open_total = int(
        db.execute(
            select(func.count())
            .select_from(McpScoreDispute)
            .where(McpScoreDispute.status != "resolved")
        ).scalar_one()
    )

    return {
        "days": int(days),
        "buckets": [
            {"bucket": bucket, "count": bucket_counts[bucket]}
            for bucket in BUCKETS
        ],
        "median_days": float(median(latencies)) if latencies else 0.0,
        "p90_days": _p90(latencies),
        "by_reason": by_reason,
        "resolved_total": len(latencies),
        "open_total": open_total,
    }


# Alias used by contract tests and service routers that prefer an explicit
# computation name.
compute_dispute_resolution_latency_days = dispute_resolution_latency_days


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpScoreDispute(
                server_id="00000000-0000-0000-0000-000000000001",
                submitted_by="user-1",
                proposed_overall_risk=0.5,
                proposed_axes=None,
                reason_category="access",
                explanation="Resolved same day",
                status="resolved",
                admin_note=None,
                created_at=now - timedelta(hours=12),
                resolved_at=now,
            ),
            McpScoreDispute(
                server_id="00000000-0000-0000-0000-000000000002",
                submitted_by="user-2",
                proposed_overall_risk=0.5,
                proposed_axes=None,
                reason_category="availability",
                explanation="Resolved after two days",
                status="resolved",
                admin_note=None,
                created_at=now - timedelta(days=2),
                resolved_at=now,
            ),
            McpScoreDispute(
                server_id="00000000-0000-0000-0000-000000000003",
                submitted_by="user-3",
                proposed_overall_risk=0.5,
                proposed_axes=None,
                reason_category="access",
                explanation="Open dispute",
                status="open",
                admin_note=None,
                created_at=now,
                resolved_at=None,
            ),
            McpScoreDispute(
                server_id="00000000-0000-0000-0000-000000000004",
                submitted_by="user-4",
                proposed_overall_risk=0.5,
                proposed_axes=None,
                reason_category="availability",
                explanation="Open dispute",
                status="open",
                admin_note=None,
                created_at=now,
                resolved_at=None,
            ),
            McpScoreDispute(
                server_id="00000000-0000-0000-0000-000000000005",
                submitted_by="user-5",
                proposed_overall_risk=0.5,
                proposed_axes=None,
                reason_category="other",
                explanation="Open dispute",
                status="open",
                admin_note=None,
                created_at=now,
                resolved_at=None,
            ),
        ]
    )
    session.commit()
    session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/disputes/resolution-latency")
    def resolution_latency(days: int = 30, db: Session = Depends(get_session)):
        return dispute_resolution_latency_days(db, days)

    response = TestClient(that_app).get(
        "/api/disputes/resolution-latency",
        params={"days": 30},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["resolved_total"] == 2
    assert next(
        item["count"] for item in payload["buckets"] if item["bucket"] == "same-day"
    ) == 1
    assert payload["median_days"] == 1.25
    assert payload["open_total"] == 3
    print("PASS")