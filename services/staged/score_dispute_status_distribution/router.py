from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import get_status_distribution

router = APIRouter(prefix="/api", tags=["score-dispute-status-distribution"])


class StatusBucketResponse(BaseModel):
    count: int
    oldest_created_at: datetime | None
    proposed_overall_risk_breakdown: dict[str, int]


class StatusDistributionResponse(BaseModel):
    total: int
    by_status: dict[str, StatusBucketResponse]
    unresolved_total: int


@router.get(
    "/disputes/status-distribution",
    response_model=StatusDistributionResponse,
)
def get_score_dispute_status_distribution(
    db: Session = Depends(get_session),
) -> StatusDistributionResponse:
    return StatusDistributionResponse(**get_status_distribution(db))


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine, checkfirst=True)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    rows = [
        McpScoreDispute(
            server_id=1,
            submitted_by="analyst@example.com",
            proposed_overall_risk="low",
            proposed_axes=None,
            reason_category="score_mismatch",
            explanation="Initial review",
            status="open",
            admin_note=None,
            created_at=now - timedelta(hours=3),
            resolved_at=None,
        ),
        McpScoreDispute(
            server_id=2,
            submitted_by="analyst@example.com",
            proposed_overall_risk="high",
            proposed_axes=None,
            reason_category="score_mismatch",
            explanation="Escalated review",
            status="open",
            admin_note=None,
            created_at=now - timedelta(hours=2),
            resolved_at=None,
        ),
        McpScoreDispute(
            server_id=3,
            submitted_by="analyst@example.com",
            proposed_overall_risk="medium",
            proposed_axes=None,
            reason_category="score_mismatch",
            explanation="Completed review",
            status="resolved",
            admin_note=None,
            created_at=now - timedelta(hours=1),
            resolved_at=now,
        ),
        McpScoreDispute(
            server_id=4,
            submitted_by="analyst@example.com",
            proposed_overall_risk="medium",
            proposed_axes=None,
            reason_category="score_mismatch",
            explanation="Rejected review",
            status="rejected",
            admin_note=None,
            created_at=now,
            resolved_at=None,
        ),
    ]

    with TestSession() as session:
        session.add_all(rows)
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/disputes/status-distribution")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["by_status"]["open"]["count"] == 2
    assert payload["unresolved_total"] == 2
    assert sum(payload["by_status"]["open"]["proposed_overall_risk_breakdown"].values()) == 2
    print("PASS")