"""Logic for the MCP score disputes status-ageing API."""
from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None

    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _days_between(start: Any, end: Any) -> Optional[float]:
    start_dt = _as_datetime(start)
    end_dt = _as_datetime(end)
    if start_dt is None or end_dt is None:
        return None
    return max(0.0, (end_dt - start_dt).total_seconds() / 86400.0)


def compute_status_ageing(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compute dispute status, age, latency, and reason-category statistics."""
    rows = db.execute(select(McpScoreDispute)).scalars().all()
    now = datetime.now(timezone.utc)

    status_counts: Counter[str] = Counter()
    reason_counts: Counter[str] = Counter()
    unresolved_ages: List[float] = []
    resolution_latencies: List[float] = []

    for dispute in rows:
        status = dispute.status
        status_key = str(status) if status is not None else "unknown"
        status_counts[status_key] += 1

        reason = dispute.reason_category
        reason_key = str(reason) if reason is not None else "unknown"
        reason_counts[reason_key] += 1

        is_resolved = str(status).strip().lower() == "resolved" if status is not None else False
        if is_resolved:
            latency = _days_between(dispute.created_at, dispute.resolved_at)
            if latency is not None:
                resolution_latencies.append(latency)
        else:
            age = _days_between(dispute.created_at, now)
            if age is not None:
                unresolved_ages.append(age)

    open_median = float(median(unresolved_ages)) if unresolved_ages else None
    resolved_median = float(median(resolution_latencies)) if resolution_latencies else None

    return {
        "days": int(days),
        "total": len(rows),
        "by_status": [
            {"status": status, "count": count}
            for status, count in sorted(status_counts.items())
        ],
        "open_median_age_days": open_median,
        "resolved_median_latency_days": resolved_median,
        "by_reason": [
            {"reason_category": reason, "count": count}
            for reason, count in sorted(reason_counts.items())
        ],
    }


def status_ageing_summary(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for the status-ageing computation."""
    return compute_status_ageing(db, days)


def get_status_ageing_summary(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for the status-ageing computation."""
    return compute_status_ageing(db, days)


def status_ageing(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for the status-ageing computation."""
    return compute_status_ageing(db, days)


def get_status_ageing(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for the status-ageing computation."""
    return compute_status_ageing(db, days)


def status_ageing_metrics(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for the status-ageing computation."""
    return compute_status_ageing(db, days)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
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
    TestingSession = sessionmaker(bind=engine)

    session = TestingSession()
    created_at = datetime.now(timezone.utc)
    session.add_all(
        [
            McpScoreDispute(
                id=1,
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.5,
                explanation="Open dispute",
                reason_category="vendor",
                status="open",
                created_at=created_at,
            ),
            McpScoreDispute(
                id=2,
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.4,
                explanation="Resolved dispute",
                reason_category="vendor",
                status="resolved",
                created_at=created_at,
                resolved_at=created_at + timedelta(days=2),
            ),
            McpScoreDispute(
                id=3,
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.6,
                explanation="Supplier dispute",
                reason_category="supplier",
                status="open",
                created_at=created_at,
            ),
        ]
    )
    session.commit()

    def override_get_session():
        yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/disputes/status-ageing")
    def test_status_ageing(days: int = 30, db: Session = Depends(get_session)):
        return compute_status_ageing(db, days)

    response = TestClient(test_app).get(
        "/api/disputes/status-ageing", params={"days": 30}
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 3
    assert next(item["count"] for item in payload["by_status"] if item["status"] == "open") == 2
    assert payload["resolved_median_latency_days"] == 2
    assert next(
        item["count"]
        for item in payload["by_reason"]
        if item["reason_category"] == "supplier"
    ) == 1
    print("PASS")