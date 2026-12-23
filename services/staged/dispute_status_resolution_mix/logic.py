"""Logic for the dispute status-resolution mix service."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def dispute_status_resolution_mix(db: Session) -> Dict[str, Any]:
    """Return dispute counts and resolution statistics from the real data layer."""
    status_rows = db.execute(
        select(McpScoreDispute.status, func.count(McpScoreDispute.id))
        .group_by(McpScoreDispute.status)
    ).all()

    by_status: List[Dict[str, Any]] = [
        {"status": status or "unknown", "count": int(count)}
        for status, count in sorted(
            status_rows,
            key=lambda row: (row[0] or "unknown"),
        )
    ]

    reason_rows = db.execute(
        select(McpScoreDispute.reason_category, func.count(McpScoreDispute.id))
        .group_by(McpScoreDispute.reason_category)
    ).all()

    by_reason: List[Dict[str, Any]] = [
        {"reason_category": reason_category or "unknown", "count": int(count)}
        for reason_category, count in sorted(
            reason_rows,
            key=lambda row: (row[0] or "unknown"),
        )
    ]

    resolved_with_note = int(
        db.execute(
            select(func.count(McpScoreDispute.id)).where(
                McpScoreDispute.status == "resolved",
                McpScoreDispute.admin_note.is_not(None),
                func.trim(McpScoreDispute.admin_note) != "",
            )
        ).scalar_one()
    )

    resolution_rows = db.execute(
        select(McpScoreDispute.created_at, McpScoreDispute.resolved_at).where(
            McpScoreDispute.status == "resolved",
            McpScoreDispute.resolved_at.is_not(None),
        )
    ).all()

    durations = [
        (_utc(resolved_at) - _utc(created_at)).total_seconds() / 86400.0
        for created_at, resolved_at in resolution_rows
    ]
    median_resolution_days = float(median(durations)) if durations else 0.0

    return {
        "total": sum(item["count"] for item in by_status),
        "by_status": by_status,
        "by_reason": by_reason,
        "resolved_with_note": resolved_with_note,
        "median_resolution_days": median_resolution_days,
    }


def get_status_mix(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the status-mix endpoint."""
    return dispute_status_resolution_mix(db)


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
    McpScoreDispute.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [
        McpScoreDispute(
            server_id=1,
            submitted_by="user-1",
            proposed_overall_risk=0.5,
            reason_category="risk",
            explanation="risk review",
            status="open",
            created_at=base,
        ),
        McpScoreDispute(
            server_id=1,
            submitted_by="user-1",
            proposed_overall_risk=0.5,
            reason_category="risk",
            explanation="risk review",
            status="open",
            created_at=base,
        ),
        McpScoreDispute(
            server_id=1,
            submitted_by="user-1",
            proposed_overall_risk=0.5,
            reason_category="risk",
            explanation="risk review",
            status="resolved",
            admin_note="reviewed",
            created_at=base,
            resolved_at=base.replace(day=3),
        ),
        McpScoreDispute(
            server_id=1,
            submitted_by="user-1",
            proposed_overall_risk=0.5,
            reason_category="policy",
            explanation="policy review",
            status="resolved",
            created_at=base,
            resolved_at=base.replace(day=5),
        ),
        McpScoreDispute(
            server_id=1,
            submitted_by="user-1",
            proposed_overall_risk=0.5,
            reason_category="risk",
            explanation="risk review",
            status="accepted",
            created_at=base,
        ),
        McpScoreDispute(
            server_id=1,
            submitted_by="user-1",
            proposed_overall_risk=0.5,
            reason_category="policy",
            explanation="policy review",
            status="accepted",
            created_at=base,
        ),
    ]

    with SessionLocal() as session:
        session.add_all(rows)
        session.commit()

    local_app = FastAPI()

    @local_app.get("/api/disputes/status-mix")
    def status_mix_endpoint(db: Session = Depends(get_session)):
        return dispute_status_resolution_mix(db)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(local_app).get("/api/disputes/status-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 6
    assert next(
        item["count"] for item in payload["by_status"] if item["status"] == "resolved"
    ) == 2
    assert next(
        item["count"]
        for item in payload["by_reason"]
        if item["reason_category"] == "risk"
    ) == 4
    print("PASS")