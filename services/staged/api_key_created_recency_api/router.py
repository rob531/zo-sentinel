"""HTTP surface for API key creation recency reporting."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ApiKey, Org

from .logic import api_key_created_recency

router = APIRouter(
    prefix="/api/org/api-keys",
    tags=["api_key_created_recency_api"],
)


class CreatedRecencyBucket(BaseModel):
    band: str
    count: int
    orgs: int


class CreatedRecencyResponse(BaseModel):
    days: int
    buckets: list[CreatedRecencyBucket]
    total_keys: int


def _response_payload(result: Any, days: int) -> CreatedRecencyResponse:
    if isinstance(result, dict):
        buckets = result.get("buckets", [])
        total_keys = result.get("total_keys", sum(bucket["count"] for bucket in buckets))
    else:
        buckets, total_keys = result
    return CreatedRecencyResponse(
        days=days,
        buckets=[CreatedRecencyBucket(**bucket) for bucket in buckets],
        total_keys=total_keys,
    )


@router.get("/created-recency", response_model=CreatedRecencyResponse)
def get_created_recency(
    days: int = Query(..., ge=0),
    db: Session = Depends(get_session),
) -> CreatedRecencyResponse:
    result = api_key_created_recency(db, days)
    return _response_payload(result, days)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(test_engine)
    ApiKey.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                Org(id="org-a", name="Organization A"),
                Org(id="org-b", name="Organization B"),
                ApiKey(
                    id="key-0",
                    org_id="org-a",
                    key_hash="hash-0",
                    label="newest",
                    created_at=now - timedelta(hours=12),
                ),
                ApiKey(
                    id="key-1",
                    org_id="org-a",
                    key_hash="hash-1",
                    label="five days",
                    created_at=now - timedelta(days=5),
                ),
                ApiKey(
                    id="key-2",
                    org_id="org-b",
                    key_hash="hash-2",
                    label="sixty days",
                    created_at=now - timedelta(days=60),
                ),
                ApiKey(
                    id="key-3",
                    org_id="org-b",
                    key_hash="hash-3",
                    label="two hundred days",
                    created_at=now - timedelta(days=200),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: TestSession()

    response = TestClient(test_app).get(
        "/api/org/api-keys/created-recency",
        params={"days": 365},
    )
    assert response.status_code == 200
    payload = response.json()
    assert sum(bucket["count"] for bucket in payload["buckets"]) == payload["total_keys"]
    assert any(bucket["count"] > 0 for bucket in payload["buckets"])
    assert payload["buckets"][0]["count"] == 1
    print("PASS")