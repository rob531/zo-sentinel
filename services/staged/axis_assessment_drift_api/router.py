from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

from .logic import assessment_drift

router = APIRouter(prefix="/api/axis", tags=["axis"])


class DriftBucket(BaseModel):
    bucket: str | int
    count: int


class WorstServer(BaseModel):
    server_id: str
    name: str | None = None
    risk_tier: str | None = None
    last_assessed: datetime | None = None
    latest_scored_at: datetime | None = None
    drift_days: int


class AssessmentDriftResponse(BaseModel):
    days: int
    servers_scored: int
    stale_servers: int
    stale_ratio: float
    drift_buckets: list[DriftBucket]
    worst: list[WorstServer]


@router.get("/assessment-drift", response_model=AssessmentDriftResponse)
def get_assessment_drift(
    days: int = 30,
    db: Session = Depends(get_session),
) -> AssessmentDriftResponse:
    return AssessmentDriftResponse(**assessment_drift(db, days))


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [
        ("server-1", "Server One", "high", 2),
        ("server-2", "Server Two", "medium", 5),
        ("server-3", "Server Three", "critical", 10),
    ]

    session = TestSession()
    try:
        for server_id, name, risk_tier, drift in rows:
            session.add(
                McpServerRegistry(
                    server_id=server_id,
                    name=name,
                    risk_tier=risk_tier,
                    last_assessed=base,
                )
            )
            session.add(
                McpLlmAxisScore(
                    id=f"score-{server_id}",
                    server_id=server_id,
                    axis_name="security",
                    model_version="test-model",
                    scored_at=base + timedelta(days=drift),
                )
            )
        session.commit()
    finally:
        session.close()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        test_session = TestSession()
        try:
            yield test_session
        finally:
            test_session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/axis/assessment-drift?days=3")
    assert response.status_code == 200, response.text
    payload: dict[str, Any] = response.json()
    assert payload["servers_scored"] == 3, payload
    assert sum(item["count"] for item in payload["drift_buckets"]) == 3, payload
    print("PASS")