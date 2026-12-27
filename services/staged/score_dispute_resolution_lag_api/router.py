"""HTTP surface for the score dispute resolution lag service."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import get_dispute_lag

router = APIRouter(prefix="/api", tags=["score-dispute-resolution-lag"])


class StatusCount(BaseModel):
    status: str
    count: int


class DisputeLagResponse(BaseModel):
    by_status: list[StatusCount]
    avg_resolution_days: float | None
    oldest_open_days: int
    open_total: int


@router.get("/disputes/lag", response_model=DisputeLagResponse)
def get_score_dispute_lag(
    db: Session = Depends(get_session),
) -> DisputeLagResponse:
    return DisputeLagResponse(**get_dispute_lag(db))


if __name__ == "__main__":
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

    session = TestingSession()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=50,
                explanation="Open dispute one",
                reason_category="accuracy",
                status="open",
                created_at=now - timedelta(days=3),
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=60,
                explanation="Open dispute two",
                reason_category="accuracy",
                status="open",
                created_at=now - timedelta(days=1),
            ),
            McpScoreDispute(
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=70,
                explanation="Resolved dispute",
                reason_category="accuracy",
                status="resolved",
                created_at=now - timedelta(days=4),
                resolved_at=now - timedelta(days=2),
            ),
        ]
    )
    session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: session

    response = TestClient(test_app).get("/api/disputes/lag")
    assert response.status_code == 200
    payload = response.json()
    assert payload["open_total"] == 2
    assert abs(payload["avg_resolution_days"] - 2.0) <= 0.1
    print("PASS")