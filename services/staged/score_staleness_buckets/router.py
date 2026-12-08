"""router.py -- the service's HTTP surface for score staleness buckets.

Exposes `router` for spine mounting and delegates all data access and
aggregation to the service's relative logic module.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

from .logic import get_staleness_buckets


router = APIRouter(prefix="/api/scores", tags=["scores"])


class TierMix(BaseModel):
    HIGH: int
    MEDIUM: int
    LOW: int
    UNASSAYED: int


class StalenessBucket(BaseModel):
    bucket: str
    server_count: int
    avg_age_days: float
    tier_mix: TierMix


class StalenessBucketsResponse(BaseModel):
    days: int
    buckets: list[StalenessBucket]
    stale_server_count: int


@router.get(
    "/staleness-buckets",
    response_model=StalenessBucketsResponse,
)
def staleness_buckets(
    days: int = Query(default=30, ge=1),
    db: Session = Depends(get_session),
) -> StalenessBucketsResponse:
    result = get_staleness_buckets(db, days)
    return StalenessBucketsResponse(**result)


if __name__ == "__main__":
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    seeded = [
        ("staleness-server-0", now, "HIGH"),
        ("staleness-server-3", now - timedelta(days=3), "MEDIUM"),
        ("staleness-server-60", now - timedelta(days=60), "LOW"),
        ("staleness-server-200", now - timedelta(days=200), "UNASSAYED"),
    ]

    with TestSession() as session:
        for index, (server_id, scored_at, tier) in enumerate(seeded, start=1):
            session.add(
                McpServerRegistry(
                    server_id=server_id,
                    name=server_id,
                    risk_tier=tier,
                )
            )
            session.add(
                McpLlmAxisScore(
                    id=index,
                    server_id=server_id,
                    axis_name="security",
                    model_version="test-model",
                    p_top=0.5,
                    scored_at=scored_at,
                )
            )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    client = TestClient(test_app)
    response = client.get("/api/scores/staleness-buckets", params={"days": 30})

    assert response.status_code == 200
    payload = response.json()
    labels = {bucket["bucket"] for bucket in payload["buckets"]}
    assert "0-1d" in labels
    assert "31-90d" in labels
    assert sum(bucket["server_count"] for bucket in payload["buckets"]) == 4
    assert payload["stale_server_count"] >= 1
    print("PASS")