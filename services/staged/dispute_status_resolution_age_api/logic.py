"""logic.py -- the service's data/computation layer (one concern, one file)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_OPEN_STATUSES = {"open", "pending"}


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_band(age_hours: float) -> str:
    if age_hours < 24:
        return "under_24h"
    if age_hours < 72:
        return "1_3d"
    if age_hours < 168:
        return "3_7d"
    return "over_7d"


def status_resolution_age(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return dispute counts and resolution-age statistics for recent disputes."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(0, int(days)))
    disputes = db.execute(
        select(McpScoreDispute)
        .where(McpScoreDispute.created_at >= cutoff)
        .order_by(McpScoreDispute.created_at.asc(), McpScoreDispute.id.asc())
    ).scalars().all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for dispute in disputes:
        status = str(dispute.status or "unknown")
        entry = grouped.setdefault(
            status,
            {
                "status": status,
                "dispute_count": 0,
                "resolved_count": 0,
                "ages": [],
                "age_bands": {
                    "under_24h": 0,
                    "1_3d": 0,
                    "3_7d": 0,
                    "over_7d": 0,
                },
            },
        )
        entry["dispute_count"] += 1

        normalized_status = status.lower()
        if normalized_status in _OPEN_STATUSES or dispute.resolved_at is None:
            continue

        created_at = _utc(dispute.created_at)
        resolved_at = _utc(dispute.resolved_at)
        age_hours = max(0.0, (resolved_at - created_at).total_seconds() / 3600.0)
        entry["resolved_count"] += 1
        entry["ages"].append(age_hours)
        entry["age_bands"][_age_band(age_hours)] += 1

    statuses: List[Dict[str, Any]] = []
    for status in sorted(grouped):
        entry = grouped[status]
        ages = entry.pop("ages")
        if ages:
            entry["avg_resolution_hours"] = float(sum(ages) / len(ages))
            entry["max_resolution_hours"] = float(max(ages))
        else:
            entry["avg_resolution_hours"] = None
            entry["max_resolution_hours"] = None
        statuses.append(entry)

    return {
        "days": int(days),
        "statuses": statuses,
        "total": sum(status["dispute_count"] for status in statuses),
    }


dispute_status_resolution_age = status_resolution_age
get_status_resolution_age = status_resolution_age


if __name__ == "__main__":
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
    McpScoreDispute.__table__.create(engine, checkfirst=True)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def session_override():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    now = datetime.now(timezone.utc)
    seed_session = session_factory()
    seed_session.add_all(
        [
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.5,
                explanation="test dispute",
                reason_category="test",
                status="open",
                created_at=now,
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.5,
                explanation="test dispute",
                reason_category="test",
                status="resolved",
                created_at=now - timedelta(hours=1),
                resolved_at=now + timedelta(hours=1),
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.5,
                explanation="test dispute",
                reason_category="test",
                status="closed",
                created_at=now - timedelta(days=10),
                resolved_at=now,
            ),
        ]
    )
    seed_session.commit()
    seed_session.close()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = session_override

    @that_app.get("/api/disputes/status-resolution-age")
    def status_resolution_age_endpoint(days: int = 30, db: Session = Depends(get_session)):
        return status_resolution_age(db, days)

    response = TestClient(that_app).get("/api/disputes/status-resolution-age?days=30")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 3, payload

    open_status = next(status for status in payload["statuses"] if status["status"] == "open")
    assert open_status["resolved_count"] == 0, payload
    assert open_status["avg_resolution_hours"] is None, payload

    assert any(
        status["age_bands"]["over_7d"] == 1
        for status in payload["statuses"]
    ), payload

    print("PASS")