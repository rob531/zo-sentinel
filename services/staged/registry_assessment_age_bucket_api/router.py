"""HTTP surface for the registry assessment-age bucket API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import assessment_age_buckets

router = APIRouter(prefix="/api/registry", tags=["registry"])

_BUCKET_ORDER = (
    "0-1d",
    "1-7d",
    "7-30d",
    "30-90d",
    "90d-plus",
    "never_assessed",
)


class AssessmentAgeBucket(BaseModel):
    bucket: str
    count: int
    share: float


class AssessmentAgeResponse(BaseModel):
    days: int
    total: int
    buckets: list[AssessmentAgeBucket]


@router.get("/assessment-age", response_model=AssessmentAgeResponse)
def get_assessment_age(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> AssessmentAgeResponse:
    raw_buckets = assessment_age_buckets(db, days)

    if isinstance(raw_buckets, dict):
        counts = {str(bucket): int(count) for bucket, count in raw_buckets.items()}
    else:
        counts = {}
        for item in raw_buckets:
            if isinstance(item, dict):
                bucket = str(item["bucket"])
                count = int(item["count"])
            else:
                bucket = str(item.bucket)
                count = int(item.count)
            counts[bucket] = count

    total = sum(counts.values())
    buckets = [
        AssessmentAgeBucket(
            bucket=bucket,
            count=counts.get(bucket, 0),
            share=round(counts.get(bucket, 0) / total, 4) if total else 0.0,
        )
        for bucket in _BUCKET_ORDER
    ]
    return AssessmentAgeResponse(days=days, total=total, buckets=buckets)


if __name__ == "__main__":
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = SessionLocal()

    now = datetime.utcnow()
    db.add_all(
        [
            McpServerRegistry(server_id="age-0", last_assessed=now),
            McpServerRegistry(
                server_id="age-3", last_assessed=now - timedelta(days=3)
            ),
            McpServerRegistry(
                server_id="age-20", last_assessed=now - timedelta(days=20)
            ),
            McpServerRegistry(
                server_id="age-200", last_assessed=now - timedelta(days=200)
            ),
            McpServerRegistry(server_id="age-never", last_assessed=None),
        ]
    )
    db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/registry/assessment-age", params={"days": 30}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 5, payload
    bucket_counts = {
        item["bucket"]: item["count"] for item in payload["buckets"]
    }
    assert bucket_counts["never_assessed"] == 1, payload
    assert bucket_counts["0-1d"] == 1, payload
    print("PASS")