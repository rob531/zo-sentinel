"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


_RESOLVED_STATUSES = ("resolved", "rejected")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _open_condition():
    return and_(
        McpScoreDispute.status != "resolved",
        McpScoreDispute.status != "rejected",
    )


def _age_days(created_at: datetime, now: datetime) -> float:
    return max(0.0, (now - _as_utc(created_at)).total_seconds() / 86400.0)


def compute_status_mix(db: Session) -> Dict[str, Any]:
    """Compute the score-dispute lifecycle summary from the real app table."""
    now = datetime.now(timezone.utc)
    open_condition = _open_condition()

    totals_row = db.execute(
        select(
            func.count(McpScoreDispute.id),
            func.coalesce(
                func.sum(case((open_condition, 1), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (McpScoreDispute.status.in_(_RESOLVED_STATUSES), 1),
                        else_=0,
                    )
                ),
                0,
            ),
        )
    ).one()
    disputes, open_disputes, resolved_disputes = (
        int(totals_row[0]),
        int(totals_row[1]),
        int(totals_row[2]),
    )

    resolution_rate = (
        float(resolved_disputes) / float(disputes) if disputes else 0.0
    )

    status_rows = db.execute(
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
            "status": status or "unknown",
            "count": int(count),
            "oldest_created_at": oldest_created_at,
            "newest_created_at": newest_created_at,
        }
        for status, count, oldest_created_at, newest_created_at in status_rows
    ]

    open_rows = db.execute(
        select(McpScoreDispute.created_at).where(open_condition)
    ).all()
    open_ages = sorted(
        _age_days(created_at, now) for (created_at,) in open_rows if created_at
    )

    if open_ages:
        median_open_age_days = round(float(median(open_ages)), 2)
        p95_index = max(0, min(len(open_ages) - 1, int(len(open_ages) * 0.95 + 0.999999) - 1))
        p95_open_age_days = round(float(open_ages[p95_index]), 2)
    else:
        median_open_age_days = 0.0
        p95_open_age_days = 0.0

    server_rows = db.execute(
        select(
            McpScoreDispute.server_id,
            func.count(McpScoreDispute.id),
        )
        .group_by(McpScoreDispute.server_id)
        .order_by(func.count(McpScoreDispute.id).desc(), McpScoreDispute.server_id)
    ).all()

    top_servers = [
        {"server_id": server_id, "count": int(count)}
        for server_id, count in server_rows
    ]

    return {
        "generated_at": now,
        "totals": {
            "disputes": disputes,
            "open": open_disputes,
            "resolved": resolved_disputes,
            "resolution_rate": round(resolution_rate, 4),
            "median_open_age_days": median_open_age_days,
            "p95_open_age_days": p95_open_age_days,
        },
        "by_status": by_status,
        "top_servers": top_servers,
    }


def status_mix(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for the service router."""
    return compute_status_mix(db)


def get_status_mix(db: Session) -> Dict[str, Any]:
    """Compatibility entry point for callers using a getter-style name."""
    return compute_status_mix(db)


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
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    local_app = FastAPI()

    @local_app.get("/api/score-disputes/status-mix")
    def local_status_mix(session: Session = Depends(get_session)):
        return compute_status_mix(session)

    local_app.dependency_overrides[get_session] = lambda: session_factory()

    base_time = datetime.now(timezone.utc) - timedelta(days=10)
    with session_factory() as session:
        session.add_all(
            [
                McpScoreDispute(
                    id=1,
                    server_id=101,
                    submitted_by=1,
                    proposed_overall_risk=0.5,
                    reason_category="risk_score",
                    explanation="test dispute",
                    status="open",
                    created_at=base_time,
                ),
                McpScoreDispute(
                    id=2,
                    server_id=102,
                    submitted_by=1,
                    proposed_overall_risk=0.6,
                    reason_category="risk_score",
                    explanation="test dispute",
                    status="resolved",
                    created_at=base_time - timedelta(days=1),
                ),
                McpScoreDispute(
                    id=3,
                    server_id=103,
                    submitted_by=2,
                    proposed_overall_risk=0.7,
                    reason_category="risk_score",
                    explanation="test dispute",
                    status="rejected",
                    created_at=base_time - timedelta(days=2),
                ),
                McpScoreDispute(
                    id=4,
                    server_id=101,
                    submitted_by=2,
                    proposed_overall_risk=0.8,
                    reason_category="risk_score",
                    explanation="test dispute",
                    status="resolved",
                    created_at=base_time - timedelta(days=3),
                ),
            ]
        )
        session.commit()

    with TestClient(local_app) as client:
        response = client.get("/api/score-disputes/status-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["disputes"] == 4
        assert payload["totals"]["open"] == 1
        assert len(payload["by_status"]) == 3

    print("PASS")