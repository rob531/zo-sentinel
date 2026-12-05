"""HTTP surface for dispute outcome breakdown."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session

try:
    from .logic import aggregate_dispute_outcomes
except ImportError:
    try:
        from .logic import get_dispute_outcome_breakdown as aggregate_dispute_outcomes
    except ImportError:
        from .logic import dispute_outcome_breakdown as aggregate_dispute_outcomes


router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class ReasonCount(BaseModel):
    reason_category: str
    count: int


class DisputeOutcomeResponse(BaseModel):
    total: int
    by_status: dict[str, int]
    by_reason: list[ReasonCount]
    median_resolution_hours: float | None
    stale_open_count: int


@router.get("/outcomes", response_model=DisputeOutcomeResponse)
def get_dispute_outcomes(db: Session = Depends(get_session)) -> DisputeOutcomeResponse:
    result: Any = aggregate_dispute_outcomes(db)
    return DisputeOutcomeResponse.model_validate(result)


def _run_self_test() -> None:
    from app.models import Base, McpScoreDispute

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestingSession()

    now = datetime.utcnow()
    rows = [
        McpScoreDispute(
            server_id=1,
            submitted_by="user-1",
            proposed_overall_risk=0.8,
            explanation="First resolved dispute",
            reason_category="risk",
            status="resolved",
            created_at=now - timedelta(hours=6),
            resolved_at=now - timedelta(hours=4),
        ),
        McpScoreDispute(
            server_id=1,
            submitted_by="user-2",
            proposed_overall_risk=0.6,
            explanation="Second resolved dispute",
            reason_category="policy",
            status="resolved",
            created_at=now - timedelta(hours=8),
            resolved_at=now - timedelta(hours=4),
        ),
        McpScoreDispute(
            server_id=1,
            submitted_by="user-3",
            proposed_overall_risk=0.4,
            explanation="Recent open dispute",
            reason_category="risk",
            status="open",
            created_at=now - timedelta(days=2),
        ),
        McpScoreDispute(
            server_id=1,
            submitted_by="user-4",
            proposed_overall_risk=0.3,
            explanation="Stale open dispute",
            reason_category="policy",
            status="open",
            created_at=now - timedelta(days=40),
        ),
    ]
    session.add_all(rows)
    session.commit()

    def override_get_session():
        yield session

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    response = TestClient(application).get("/api/disputes/outcomes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["by_status"] == {"open": 2, "resolved": 2}
    assert payload["stale_open_count"] == 1
    assert payload["median_resolution_hours"] is not None
    print("PASS")


if __name__ == "__main__":
    _run_self_test()