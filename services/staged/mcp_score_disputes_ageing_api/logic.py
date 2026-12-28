"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative application model through the real SQLAlchemy session and
computes dispute status totals, OPEN ageing buckets, OPEN reason breakdowns,
and the mean resolution age.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import and_, case, func, literal, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def _age_expression(db: Session, column):
    """Return age in days using portable arithmetic without PostgreSQL AGE()."""
    dialect = db.get_bind().dialect.name

    if dialect == "postgresql":
        return func.extract("epoch", func.current_timestamp() - column) / 86400.0

    # julianday() provides the equivalent arithmetic for the SQLite self-test.
    return func.julianday(func.current_timestamp()) - func.julianday(column)


def _resolution_age_expression(db: Session):
    """Return the elapsed time between dispute creation and resolution."""
    dialect = db.get_bind().dialect.name

    if dialect == "postgresql":
        return (
            func.extract(
                "epoch",
                McpScoreDispute.resolved_at - McpScoreDispute.created_at,
            )
            / 86400.0
        )

    return (
        func.julianday(McpScoreDispute.resolved_at)
        - func.julianday(McpScoreDispute.created_at)
    )


def get_ageing_data(db: Session) -> Dict[str, Any]:
    """Compute the complete dispute ageing report."""
    total_row = db.execute(
        select(func.count()).select_from(McpScoreDispute)
    ).one()
    total = int(total_row[0])

    status_rows = db.execute(
        select(McpScoreDispute.status, func.count())
        .group_by(McpScoreDispute.status)
    ).all()
    by_status: Dict[str, int] = {}
    for status, count in status_rows:
        by_status[status or "unknown"] = int(count)

    age = _age_expression(db, McpScoreDispute.created_at)
    bucket = case(
        (and_(age >= 0, age <= 7), literal("0-7")),
        (and_(age > 7, age <= 30), literal("8-30")),
        (and_(age > 30, age <= 90), literal("31-90")),
        else_=literal("90+"),
    )

    bucket_rows = db.execute(
        select(bucket.label("bucket"), func.count())
        .where(McpScoreDispute.status == "OPEN")
        .group_by(bucket)
    ).all()
    open_ageing: List[Dict[str, Any]] = [
        {"bucket": row_bucket, "count": int(count)}
        for row_bucket, count in bucket_rows
    ]
    open_ageing.sort(
        key=lambda item: {"0-7": 0, "8-30": 1, "31-90": 2, "90+": 3}.get(
            item["bucket"], 4
        )
    )

    reason_rows = db.execute(
        select(McpScoreDispute.reason_category, func.count())
        .where(McpScoreDispute.status == "OPEN")
        .group_by(McpScoreDispute.reason_category)
    ).all()
    open_by_reason: Dict[str, int] = {
        reason or "unknown": int(count) for reason, count in reason_rows
    }

    resolution_age = _resolution_age_expression(db)
    mean_row = db.execute(
        select(func.avg(resolution_age)).where(
            McpScoreDispute.resolved_at.is_not(None)
        )
    ).one()
    mean_resolved_age_days: Optional[float] = (
        float(mean_row[0]) if mean_row[0] is not None else None
    )

    return {
        "total": total,
        "by_status": by_status,
        "open_ageing": open_ageing,
        "open_by_reason": open_by_reason,
        "mean_resolved_age_days": mean_resolved_age_days,
    }


# Compatibility names for thin routers and direct contract consumers.
get_disputes_ageing = get_ageing_data
get_ageing_report = get_ageing_data
get_dispute_ageing = get_ageing_data


if __name__ == "__main__":
    from datetime import datetime, timedelta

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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    test_db = TestingSession()

    now = datetime.utcnow()
    test_db.add_all(
        [
            McpScoreDispute(
                id=1,
                server_id=1,
                submitted_by=1,
                status="OPEN",
                reason_category="accuracy",
                explanation="Test dispute",
                proposed_overall_risk=0.5,
                created_at=now - timedelta(days=2),
            ),
            McpScoreDispute(
                id=2,
                server_id=1,
                submitted_by=1,
                status="OPEN",
                reason_category="classification",
                explanation="Test dispute",
                proposed_overall_risk=0.5,
                created_at=now - timedelta(days=40),
            ),
            McpScoreDispute(
                id=3,
                server_id=1,
                submitted_by=1,
                status="RESOLVED",
                reason_category="accuracy",
                explanation="Test dispute",
                proposed_overall_risk=0.5,
                created_at=now - timedelta(days=10),
                resolved_at=now - timedelta(days=1),
            ),
            McpScoreDispute(
                id=4,
                server_id=1,
                submitted_by=1,
                status="CLOSED",
                reason_category="other",
                explanation="Test dispute",
                proposed_overall_risk=0.5,
                created_at=now - timedelta(days=200),
            ),
        ]
    )
    test_db.commit()

    local_app = FastAPI()

    def override_session():
        yield test_db

    local_app.dependency_overrides[get_session] = override_session

    @local_app.get("/api/disputes/ageing")
    def ageing_endpoint(db: Session = Depends(get_session)):
        return get_ageing_data(db)

    response = TestClient(local_app).get("/api/disputes/ageing")
    assert response.status_code == 200
    payload = response.json()
    assert payload["by_status"]["OPEN"] == 2
    assert next(
        item["count"] for item in payload["open_ageing"] if item["bucket"] == "0-7"
    ) == 1
    assert next(
        item["count"] for item in payload["open_ageing"] if item["bucket"] == "31-90"
    ) == 1

    test_db.close()
    print("PASS")