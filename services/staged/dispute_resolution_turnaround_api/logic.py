"""Data and computation layer for dispute resolution turnaround metrics."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from math import ceil
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI, Query
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_STATUS_KEYS = ("open", "resolved", "rejected", "pending")


def _as_utc(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _percentile(values: List[float], percentile: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, int(ceil(percentile * len(ordered))))
    return ordered[rank - 1]


def resolution_turnaround_metrics(db: Session, days: int) -> Dict[str, Any]:
    """Compute dispute turnaround metrics for disputes created recently."""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(days=days)

    disputes = db.execute(
        select(McpScoreDispute).where(
            McpScoreDispute.created_at >= cutoff,
            McpScoreDispute.created_at <= now,
        )
    ).scalars().all()

    by_status: Dict[str, int] = {}
    resolution_hours: List[float] = []
    stale_open_count = 0

    for dispute in disputes:
        status = dispute.status or "unknown"
        by_status[status] = by_status.get(status, 0) + 1

        created_at = _as_utc(dispute.created_at)
        resolved_at = _as_utc(dispute.resolved_at)
        if status == "resolved" and created_at is not None and resolved_at is not None:
            hours = (resolved_at - created_at).total_seconds() / 3600.0
            resolution_hours.append(max(0.0, hours))

        if (
            created_at is not None
            and status not in ("resolved", "rejected")
            and now.replace(tzinfo=timezone.utc) - created_at > timedelta(days=14)
        ):
            stale_open_count += 1

    return {
        "days": days,
        "total": len(disputes),
        "by_status": by_status,
        "median_resolution_hours": _percentile(resolution_hours, 0.50),
        "p90_resolution_hours": _percentile(resolution_hours, 0.90),
        "stale_open_count": stale_open_count,
    }


def get_resolution_turnaround(
    days: int = Query(30, ge=1),
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Return dispute resolution turnaround metrics."""
    return resolution_turnaround_metrics(db, days)


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    that_app = FastAPI()

    @that_app.get("/api/disputes/resolution-turnaround")
    def turnaround_endpoint(
        days: int = Query(30, ge=1),
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return resolution_turnaround_metrics(db, days)

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    that_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session = SessionLocal()
    try:
        resolved_created = now - timedelta(days=2)
        old_created = now - timedelta(days=20)
        seeded = [
            McpScoreDispute(
                id=1,
                server_id=1,
                status="resolved",
                reason_category="risk_score",
                explanation="two hour resolution",
                submitted_by="self-test",
                proposed_overall_risk=0.5,
                created_at=resolved_created,
                resolved_at=resolved_created + timedelta(hours=2),
            ),
            McpScoreDispute(
                id=2,
                server_id=1,
                status="resolved",
                reason_category="risk_score",
                explanation="twenty hour resolution",
                submitted_by="self-test",
                proposed_overall_risk=0.5,
                created_at=resolved_created,
                resolved_at=resolved_created + timedelta(hours=20),
            ),
            McpScoreDispute(
                id=3,
                server_id=1,
                status="open",
                reason_category="risk_score",
                explanation="stale open dispute",
                submitted_by="self-test",
                proposed_overall_risk=0.5,
                created_at=old_created,
            ),
            McpScoreDispute(
                id=4,
                server_id=1,
                status="open",
                reason_category="risk_score",
                explanation="stale open dispute",
                submitted_by="self-test",
                proposed_overall_risk=0.5,
                created_at=old_created,
            ),
            McpScoreDispute(
                id=5,
                server_id=1,
                status="open",
                reason_category="risk_score",
                explanation="stale open dispute",
                submitted_by="self-test",
                proposed_overall_risk=0.5,
                created_at=old_created,
            ),
        ]
        session.add_all(seeded)
        session.commit()
    finally:
        session.close()

    with TestClient(that_app) as client:
        response = client.get(
            "/api/disputes/resolution-turnaround",
            params={"days": 30},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 5
        assert payload["by_status"] == {"resolved": 2, "open": 3}
        assert abs(payload["median_resolution_hours"] - 2.0) <= 1e-6
        assert payload["p90_resolution_hours"] == 20.0
        assert payload["stale_open_count"] == 3

    print("PASS")