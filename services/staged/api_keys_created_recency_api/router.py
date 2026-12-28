"""HTTP surface for API key creation recency reporting."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey

from .logic import compute_key_creation_recency

router = APIRouter(prefix="/api", tags=["api-keys"])


class RecencyBucket(BaseModel):
    bucket: str
    count: int


class ApiKeysCreatedRecencyResponse(BaseModel):
    total: int
    buckets: list[RecencyBucket]
    oldest_created_at: str
    newest_created_at: str
    median_age_days: float


@router.get(
    "/api-keys/created-recency",
    response_model=ApiKeysCreatedRecencyResponse,
)
def get_api_keys_created_recency(
    db: Session = Depends(get_session),
) -> ApiKeysCreatedRecencyResponse:
    result: dict[str, Any] = compute_key_creation_recency(db)
    return ApiKeysCreatedRecencyResponse(**result)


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
    ApiKey.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    test_session = TestSession()
    test_session.add_all(
        [
            ApiKey(
                id="recency-key-1",
                key_hash="hash-1",
                label="recent",
                org_id="test-org",
                created_at=now - timedelta(hours=1),
            ),
            ApiKey(
                id="recency-key-2",
                key_hash="hash-2",
                label="ten-days",
                org_id="test-org",
                created_at=now - timedelta(days=10),
            ),
            ApiKey(
                id="recency-key-3",
                key_hash="hash-3",
                label="old",
                org_id="test-org",
                created_at=now - timedelta(days=400),
            ),
        ]
    )
    test_session.commit()

    def override_get_session() -> Any:
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/api-keys/created-recency")
        payload = response.json()

        assert response.status_code == 200
        assert payload["total"] == 3
        buckets = {item["bucket"]: item["count"] for item in payload["buckets"]}
        assert buckets["24h"] == 1
        assert buckets["older"] == 1
        assert "key_hash" not in payload

    print("PASS")