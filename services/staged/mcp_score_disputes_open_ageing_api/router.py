"""HTTP surface for the score-dispute open-ageing service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

from .logic import compute_open_dispute_ageing

router = APIRouter(prefix="/api", tags=["disputes"])


class AgeingBucket(BaseModel):
    bucket: str
    count: int


class OpenDisputeAgeingResponse(BaseModel):
    open_total: int
    buckets: list[AgeingBucket]
    oldest_open_created_at: str
    median_open_age_days: float


@router.get(
    "/disputes/open-ageing",
    response_model=OpenDisputeAgeingResponse,
)
def get_open_dispute_ageing(
    db: Session = Depends(get_session),
) -> OpenDisputeAgeingResponse:
    result = compute_open_dispute_ageing(db)
    return OpenDisputeAgeingResponse(**result)


if __name__ == "__main__":
    from datetime import datetime, timedelta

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
    testing_session = sessionmaker(bind=engine)()

    now = datetime.utcnow()
    testing_session.add_all(
        [
            McpScoreDispute(
                server_id="server-open-recent",
                status="open",
                proposed_overall_risk="high",
                reason_category="model_disagreement",
                explanation="Recently submitted dispute.",
                submitted_by="analyst-1",
                created_at=now - timedelta(hours=2),
            ),
            McpScoreDispute(
                server_id="server-open-old",
                status="open",
                proposed_overall_risk="medium",
                reason_category="model_disagreement",
                explanation="Old unresolved dispute.",
                submitted_by="analyst-1",
                created_at=now - timedelta(days=45),
            ),
            McpScoreDispute(
                server_id="server-resolved",
                status="resolved",
                proposed_overall_risk="low",
                reason_category="model_disagreement",
                explanation="Resolved dispute.",
                submitted_by="analyst-1",
                created_at=now - timedelta(days=60),
                resolved_at=now - timedelta(days=50),
            ),
        ]
    )
    testing_session.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: testing_session

    with TestClient(that_app) as client:
        response = client.get("/api/disputes/open-ageing")
        assert response.status_code == 200
        payload = response.json()
        assert payload["open_total"] == 2
        assert next(
            bucket["count"]
            for bucket in payload["buckets"]
            if bucket["bucket"] == "24h"
        ) == 1
        assert next(
            bucket["count"]
            for bucket in payload["buckets"]
            if bucket["bucket"] == "older"
        ) == 1

    testing_session.close()
    engine.dispose()
    print("PASS")