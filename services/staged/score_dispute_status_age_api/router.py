"""HTTP surface for score-dispute status and age analytics."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_status_age_breakdown

router = APIRouter(prefix="/api/disputes", tags=["disputes"])


class StatusAgeEntry(BaseModel):
    status: str
    count: int
    open_count: int
    median_open_age_hours: float
    oldest_open_age_hours: float


class ReasonCategoryEntry(BaseModel):
    reason_category: str
    count: int


class StatusAgeResponse(BaseModel):
    total: int
    by_status: list[StatusAgeEntry]
    by_reason_category: list[ReasonCategoryEntry]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@router.get("/status-age", response_model=StatusAgeResponse)
def get_status_age(
    db: Session = Depends(get_session),
    as_of: datetime = Query(default_factory=_utc_now),
) -> dict[str, Any]:
    return get_status_age_breakdown(db=db, as_of=as_of)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpScoreDispute

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        rows = [
            McpScoreDispute(
                id=1,
                server_id="server-1",
                submitted_by="user-1",
                proposed_overall_risk=80,
                explanation="First open dispute",
                reason_category="risk_score",
                status="open",
                created_at=datetime(2025, 12, 30, 0, 0),
                resolved_at=None,
            ),
            McpScoreDispute(
                id=2,
                server_id="server-2",
                submitted_by="user-2",
                proposed_overall_risk=70,
                explanation="Second open dispute",
                reason_category="classification",
                status="open",
                created_at=datetime(2025, 12, 31, 0, 0),
                resolved_at=None,
            ),
            McpScoreDispute(
                id=3,
                server_id="server-3",
                submitted_by="user-3",
                proposed_overall_risk=60,
                explanation="Approved dispute",
                reason_category="risk_score",
                status="approved",
                created_at=datetime(2025, 12, 29, 0, 0),
                resolved_at=datetime(2025, 12, 30, 0, 0),
            ),
            McpScoreDispute(
                id=4,
                server_id="server-4",
                submitted_by="user-4",
                proposed_overall_risk=50,
                explanation="Approved dispute",
                reason_category="classification",
                status="approved",
                created_at=datetime(2025, 12, 28, 0, 0),
                resolved_at=datetime(2025, 12, 29, 0, 0),
            ),
            McpScoreDispute(
                id=5,
                server_id="server-5",
                submitted_by="user-5",
                proposed_overall_risk=40,
                explanation="Rejected dispute",
                reason_category="other",
                status="rejected",
                created_at=datetime(2025, 12, 27, 0, 0),
                resolved_at=datetime(2025, 12, 28, 0, 0),
            ),
        ]
        session.add_all(rows)
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/disputes/status-age",
        params={"as_of": "2026-01-01T00:00:00Z"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 5, payload
    open_status = next(item for item in payload["by_status"] if item["status"] == "open")
    assert open_status["count"] == 2, payload
    assert open_status["open_count"] == 2, payload
    assert isinstance(open_status["median_open_age_hours"], float), payload
    assert open_status["median_open_age_hours"] >= 0, payload
    print("PASS")