"""HTTP surface for axis-score staleness buckets."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import get_staleness_buckets


router = APIRouter(prefix="/api", tags=["axis-score-staleness"])


class BucketCount(BaseModel):
    bucket: str
    count: int


class StalenessBucketsResponse(BaseModel):
    generated_at: datetime
    total_rows: int
    buckets: list[BucketCount]
    by_axis: dict[str, list[BucketCount]]


@router.get(
    "/scores/staleness/buckets",
    response_model=StalenessBucketsResponse,
)
def get_axis_score_staleness_buckets(
    db: Session = Depends(get_session),
) -> StalenessBucketsResponse:
    payload: Any = get_staleness_buckets(db)
    return StalenessBucketsResponse.model_validate(payload)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    test_db = TestSession()
    now = datetime.utcnow()
    rows = [
        McpLlmAxisScore(
            id=1,
            axis_name="overall_risk",
            model_version="self-test",
            server_id=1,
            scored_at=now - timedelta(hours=1),
        ),
        McpLlmAxisScore(
            id=2,
            axis_name="auth_strength",
            model_version="self-test",
            server_id=1,
            scored_at=now - timedelta(days=2),
        ),
        McpLlmAxisScore(
            id=3,
            axis_name="capability_breadth",
            model_version="self-test",
            server_id=1,
            scored_at=now - timedelta(days=10),
        ),
        McpLlmAxisScore(
            id=4,
            axis_name="data_sensitivity",
            model_version="self-test",
            server_id=1,
            scored_at=now - timedelta(days=60),
        ),
    ]
    test_db.add_all(rows)
    test_db.commit()

    def override_get_session():
        yield test_db

    local_app = FastAPI()
    local_app.include_router(router)
    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/scores/staleness/buckets")
        assert response.status_code == 200
        payload = response.json()
        bucket_counts = {item["bucket"]: item["count"] for item in payload["buckets"]}
        assert bucket_counts["0-6h"] == 1
        assert bucket_counts["30d+"] == 1
        assert set(payload["by_axis"]) == {
            "overall_risk",
            "auth_strength",
            "capability_breadth",
            "data_sensitivity",
            "network_egress",
            "maintainer_trust",
            "exploit_surface",
        }

    print("PASS")