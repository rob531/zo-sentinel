from __future__ import annotations

from datetime import date, datetime, timezone
from statistics import mean, median
from typing import Any, Dict, List
from uuid import uuid4

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

TERMINAL_STATUSES = {"resolved", "rejected", "withdrawn"}


def _age_days(created_at: Any) -> float:
    if isinstance(created_at, datetime):
        created = created_at
    elif isinstance(created_at, date):
        created = datetime.combine(created_at, datetime.min.time())
    elif isinstance(created_at, str):
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    else:
        return 0.0

    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)

    age = (datetime.now(timezone.utc) - created).total_seconds() / 86400.0
    return max(0.0, age)


def _open_age_summary(disputes: List[McpScoreDispute]) -> Dict[str, float]:
    ages = [
        _age_days(dispute.created_at)
        for dispute in disputes
        if (dispute.status or "") not in TERMINAL_STATUSES
    ]
    if not ages:
        return {"mean": 0.0, "median": 0.0}
    return {"mean": float(mean(ages)), "median": float(median(ages))}


def get_disputes_status(db: Session) -> Dict[str, Any]:
    """Return dispute workflow counts and open-dispute age statistics."""
    disputes = list(db.execute(select(McpScoreDispute)).scalars().all())

    status_counts: Dict[str, int] = {}
    reason_counts: Dict[str, int] = {}

    for dispute in disputes:
        status = dispute.status or "unknown"
        reason = dispute.reason_category or "unknown"
        status_counts[status] = status_counts.get(status, 0) + 1
        reason_counts[reason] = reason_counts.get(reason, 0) + 1

    open_disputes = [
        dispute
        for dispute in disputes
        if (dispute.status or "") not in TERMINAL_STATUSES
    ]
    age_summary = _open_age_summary(open_disputes)

    return {
        "total": len(disputes),
        "by_status": [
            {"status": status, "count": count}
            for status, count in sorted(status_counts.items())
        ],
        "by_reason": [
            {"reason_category": reason, "count": count}
            for reason, count in sorted(reason_counts.items())
        ],
        "open_count": len(open_disputes),
        "median_open_age_days": age_summary["median"],
    }


compute_disputes_status = get_disputes_status
get_dispute_status = get_disputes_status


if __name__ == "__main__":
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = TestingSession()
    now = datetime.now(timezone.utc)
    id_type = McpScoreDispute.__table__.c.id.type.python_type

    def dispute_id(index: int) -> Any:
        if id_type is int:
            return index
        if id_type is uuid4.__class__:
            return uuid4()
        return f"dispute-{index}"

    db.add_all(
        [
            McpScoreDispute(
                id=dispute_id(1),
                server_id="server-1",
                submitted_by="user-1",
                proposed_overall_risk=50.0,
                proposed_axes={"overall": 50.0},
                reason_category="axis_overcall",
                explanation="Test dispute",
                status="open",
                created_at=now,
            ),
            McpScoreDispute(
                id=dispute_id(2),
                server_id="server-2",
                submitted_by="user-2",
                proposed_overall_risk=60.0,
                reason_category="other",
                explanation="Test dispute",
                status="open",
                created_at=now,
            ),
            McpScoreDispute(
                id=dispute_id(3),
                server_id="server-3",
                submitted_by="user-3",
                proposed_overall_risk=70.0,
                reason_category="other",
                explanation="Test dispute",
                status="open",
                created_at=now,
            ),
            McpScoreDispute(
                id=dispute_id(4),
                server_id="server-4",
                submitted_by="user-4",
                proposed_overall_risk=80.0,
                reason_category="other",
                explanation="Test dispute",
                status="resolved",
                created_at=now,
            ),
            McpScoreDispute(
                id=dispute_id(5),
                server_id="server-5",
                submitted_by="user-5",
                proposed_overall_risk=90.0,
                reason_category="other",
                explanation="Test dispute",
                status="rejected",
                created_at=now,
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/disputes/status")
    def disputes_status(session: Session = Depends(get_session)) -> Dict[str, Any]:
        return get_disputes_status(session)

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/disputes/status")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 5
    assert payload["open_count"] == 3
    assert any(
        bucket["reason_category"] == "axis_overcall"
        for bucket in payload["by_reason"]
    )
    assert payload["median_open_age_days"] >= 0

    db.close()
    print("PASS")