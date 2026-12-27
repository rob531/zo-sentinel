"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine mounting and delegates data access to logic.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpScoreDispute

try:
    from .logic import reason_category_mix
except ImportError:
    from .logic import get_reason_category_mix as reason_category_mix


router = APIRouter(prefix="/api", tags=["disputes"])


class ReasonCategoryEntry(BaseModel):
    reason_category: str
    count: int
    open: int
    resolved: int


class ProposedOverallRiskEntry(BaseModel):
    risk: str
    count: int


class ReasonCategoryMixResponse(BaseModel):
    total: int
    by_reason_category: list[ReasonCategoryEntry]
    by_proposed_overall_risk: list[ProposedOverallRiskEntry]
    open_count: int
    median_open_age_days: float
    oldest_open_age_days: float


@router.get(
    "/disputes/reason-category-mix",
    response_model=ReasonCategoryMixResponse,
)
def get_reason_category_mix(
    db: Session = Depends(get_session),
) -> ReasonCategoryMixResponse:
    return ReasonCategoryMixResponse(**reason_category_mix(db))


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)

    local_app = FastAPI()
    local_app.include_router(router)

    def override_get_session():
        with Session(engine) as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    rows = [
        McpScoreDispute(
            id=1,
            server_id=1,
            submitted_by=1,
            proposed_overall_risk="low",
            reason_category="accuracy",
            explanation="Test dispute",
            status="open",
            created_at=now - timedelta(days=1),
        ),
        McpScoreDispute(
            id=2,
            server_id=1,
            submitted_by=1,
            proposed_overall_risk="medium",
            reason_category="accuracy",
            explanation="Test dispute",
            status="open",
            created_at=now - timedelta(days=3),
        ),
        McpScoreDispute(
            id=3,
            server_id=1,
            submitted_by=1,
            proposed_overall_risk="high",
            reason_category="coverage",
            explanation="Test dispute",
            status="resolved",
            created_at=now - timedelta(days=2),
        ),
        McpScoreDispute(
            id=4,
            server_id=1,
            submitted_by=1,
            proposed_overall_risk="low",
            reason_category="coverage",
            explanation="Test dispute",
            status="resolved",
            created_at=now - timedelta(days=4),
        ),
        McpScoreDispute(
            id=5,
            server_id=1,
            submitted_by=1,
            proposed_overall_risk="medium",
            reason_category="policy",
            explanation="Test dispute",
            status="resolved",
            created_at=now - timedelta(days=5),
        ),
        McpScoreDispute(
            id=6,
            server_id=1,
            submitted_by=1,
            proposed_overall_risk="high",
            reason_category="policy",
            explanation="Test dispute",
            status="resolved",
            created_at=now - timedelta(days=6),
        ),
    ]

    with Session(engine) as session:
        session.add_all(rows)
        session.commit()

    with TestClient(local_app) as client:
        response = client.get("/api/disputes/reason-category-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 6
        assert len(payload["by_reason_category"]) == 3
        assert sum(item["count"] for item in payload["by_reason_category"]) == 6
        assert isinstance(payload["median_open_age_days"], float)
        assert payload["median_open_age_days"] >= 0

    print("PASS")


if __name__ == "__main__":
    _self_test()