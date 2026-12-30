"""Read-only score-dispute pipeline status aggregation."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


router = APIRouter()


def _timestamp(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def get_status_mix(db: Session) -> Dict[str, Any]:
    """Summarize disputes by status and count all non-resolved disputes."""
    total = int(
        db.execute(select(func.count(McpScoreDispute.id))).scalar_one()
    )

    rows = db.execute(
        select(
            McpScoreDispute.status,
            func.count(McpScoreDispute.id),
            func.min(McpScoreDispute.created_at),
            func.max(McpScoreDispute.created_at),
        )
        .group_by(McpScoreDispute.status)
        .order_by(McpScoreDispute.status)
    ).all()

    by_status: List[Dict[str, Any]] = [
        {
            "status": str(status),
            "count": int(count),
            "oldest_created_at": _timestamp(oldest),
            "newest_created_at": _timestamp(newest),
        }
        for status, count, oldest, newest in rows
    ]

    open_total = int(
        db.execute(
            select(func.count(McpScoreDispute.id)).where(
                McpScoreDispute.status != "resolved"
            )
        ).scalar_one()
    )

    return {
        "total": total,
        "by_status": by_status,
        "open_total": open_total,
    }


status_mix = get_status_mix


@router.get("/api/disputes/status-mix")
def score_dispute_status_mix(db: Session = Depends(get_session)) -> Dict[str, Any]:
    return get_status_mix(db)


if __name__ == "__main__":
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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpScoreDispute(
                    server_id="server-self-test",
                    submitted_by="user-self-test",
                    status="open",
                    reason_category="scoring",
                    explanation="First open dispute",
                    proposed_overall_risk=0.8,
                ),
                McpScoreDispute(
                    server_id="server-self-test",
                    submitted_by="user-self-test",
                    status="open",
                    reason_category="scoring",
                    explanation="Second open dispute",
                    proposed_overall_risk=0.7,
                ),
                McpScoreDispute(
                    server_id="server-self-test",
                    submitted_by="user-self-test",
                    status="pending",
                    reason_category="evidence",
                    explanation="Pending dispute",
                    proposed_overall_risk=0.6,
                ),
                McpScoreDispute(
                    server_id="server-self-test",
                    submitted_by="user-self-test",
                    status="pending",
                    reason_category="evidence",
                    explanation="Second pending dispute",
                    proposed_overall_risk=0.5,
                ),
                McpScoreDispute(
                    server_id="server-self-test",
                    submitted_by="user-self-test",
                    status="resolved",
                    reason_category="scoring",
                    explanation="Resolved dispute",
                    proposed_overall_risk=0.4,
                    resolved_at=datetime.utcnow(),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/disputes/status-mix")
    def test_status_mix(db: Session = Depends(get_session)) -> Dict[str, Any]:
        return get_status_mix(db)

    response = TestClient(test_app).get("/api/disputes/status-mix")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 5, payload
    counts = {row["status"]: row["count"] for row in payload["by_status"]}
    assert counts == {"open": 2, "pending": 2, "resolved": 1}, payload
    assert payload["open_total"] == 4, payload
    print("PASS")