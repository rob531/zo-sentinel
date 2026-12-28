"""Data and computation layer for the score dispute status distribution service."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import Depends
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


CLOSED_STATUSES = ("resolved", "rejected", "accepted")


class DisputeStatusBucket(BaseModel):
    """Counts and unresolved-dispute details for one stored status."""

    count: int
    oldest_created_at: Optional[str]
    proposed_overall_risk_breakdown: Dict[str, int]


class DisputeStatusDistributionResponse(BaseModel):
    """Response returned by the dispute status distribution endpoint."""

    total: int
    by_status: Dict[str, DisputeStatusBucket]
    unresolved_total: int


StatusBucket = DisputeStatusBucket
StatusDistributionResponse = DisputeStatusDistributionResponse


def score_dispute_status_distribution(db: Session) -> Dict[str, Any]:
    """Compute status counts and unresolved-dispute details from the real table."""
    status_rows = db.execute(
        select(McpScoreDispute.status, func.count())
        .group_by(McpScoreDispute.status)
    ).all()

    unresolved_created_at = case(
        (
            McpScoreDispute.status.notin_(CLOSED_STATUSES),
            McpScoreDispute.created_at,
        ),
        else_=None,
    )
    oldest_rows = db.execute(
        select(McpScoreDispute.status, func.min(unresolved_created_at))
        .where(McpScoreDispute.status.notin_(CLOSED_STATUSES))
        .group_by(McpScoreDispute.status)
    ).all()

    breakdown_rows = db.execute(
        select(
            McpScoreDispute.status,
            McpScoreDispute.proposed_overall_risk,
            func.count(),
        )
        .where(McpScoreDispute.status.notin_(CLOSED_STATUSES))
        .group_by(
            McpScoreDispute.status,
            McpScoreDispute.proposed_overall_risk,
        )
    ).all()

    by_status: Dict[str, Dict[str, Any]] = {}
    for status, count in status_rows:
        status_key = str(status)
        by_status[status_key] = {
            "count": int(count),
            "oldest_created_at": None,
            "proposed_overall_risk_breakdown": {},
        }

    for status, oldest in oldest_rows:
        status_key = str(status)
        if status_key not in by_status:
            continue
        if oldest is not None:
            if isinstance(oldest, datetime):
                by_status[status_key]["oldest_created_at"] = oldest.isoformat()
            else:
                by_status[status_key]["oldest_created_at"] = str(oldest)

    for status, risk, count in breakdown_rows:
        status_key = str(status)
        if status_key not in by_status:
            continue
        risk_key = str(risk) if risk is not None else "unknown"
        by_status[status_key]["proposed_overall_risk_breakdown"][risk_key] = int(count)

    total = sum(bucket["count"] for bucket in by_status.values())
    unresolved_total = sum(
        sum(bucket["proposed_overall_risk_breakdown"].values())
        for bucket in by_status.values()
    )

    return {
        "total": total,
        "by_status": by_status,
        "unresolved_total": unresolved_total,
    }


compute_status_distribution = score_dispute_status_distribution
get_status_distribution = score_dispute_status_distribution
status_distribution = score_dispute_status_distribution


def score_dispute_status_distribution_endpoint(
    db: Session = Depends(get_session),
) -> DisputeStatusDistributionResponse:
    """Dependency-injected response wrapper for the staged router."""
    return DisputeStatusDistributionResponse(
        **score_dispute_status_distribution(db)
    )


def _self_test() -> None:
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
    session_factory = sessionmaker(bind=engine)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get(
        "/api/disputes/status-distribution",
        response_model=DisputeStatusDistributionResponse,
    )
    def endpoint(db: Session = Depends(get_session)):
        return score_dispute_status_distribution(db)

    with session_factory() as session:
        session.add_all(
            [
                McpScoreDispute(
                    server_id=1,
                    submitted_by=1,
                    proposed_overall_risk="high",
                    reason_category="data_quality",
                    explanation="First open dispute",
                    status="open",
                ),
                McpScoreDispute(
                    server_id=1,
                    submitted_by=1,
                    proposed_overall_risk="medium",
                    reason_category="coverage",
                    explanation="Second open dispute",
                    status="open",
                ),
                McpScoreDispute(
                    server_id=1,
                    submitted_by=1,
                    proposed_overall_risk="low",
                    reason_category="data_quality",
                    explanation="Resolved dispute",
                    status="resolved",
                    resolved_at=datetime.utcnow(),
                ),
                McpScoreDispute(
                    server_id=1,
                    submitted_by=1,
                    proposed_overall_risk="high",
                    reason_category="coverage",
                    explanation="Rejected dispute",
                    status="rejected",
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/disputes/status-distribution")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert payload["by_status"]["open"]["count"] == 2
        assert payload["unresolved_total"] == 2
        assert sum(
            payload["by_status"]["open"]["proposed_overall_risk_breakdown"].values()
        ) == 2

    print("PASS")


if __name__ == "__main__":
    _self_test()