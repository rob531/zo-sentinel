"""HTTP surface for the handshake observed-age buckets API."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

from .logic import get_observed_age_buckets


router = APIRouter(prefix="/api/handshakes", tags=["handshakes"])


class ObservedAgeBucket(BaseModel):
    bucket: str
    count: int


class ObservedAgeBucketsResponse(BaseModel):
    total_readings: int
    buckets: list[ObservedAgeBucket]
    servers_with_init_failure: int


@router.get(
    "/observed-age-buckets",
    response_model=ObservedAgeBucketsResponse,
)
def get_observed_age_buckets_endpoint(
    db: Session = Depends(get_session),
) -> ObservedAgeBucketsResponse:
    result = get_observed_age_buckets(db)
    return ObservedAgeBucketsResponse(
        total_readings=result["total_readings"],
        buckets=result["buckets"],
        servers_with_init_failure=result["servers_with_init_failure"],
    )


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
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    rows = [
        McpHandshakeReading(
            id=1,
            server_id="server-1",
            read_date="2025-01-01",
            init_status=200,
            observed_at=now - timedelta(hours=5),
        ),
        McpHandshakeReading(
            id=2,
            server_id="server-2",
            read_date="2025-01-01",
            init_status=200,
            observed_at=now - timedelta(days=2),
        ),
        McpHandshakeReading(
            id=3,
            server_id="server-3",
            read_date="2025-01-01",
            init_status=200,
            observed_at=now - timedelta(days=15),
        ),
        McpHandshakeReading(
            id=4,
            server_id="server-4",
            read_date="2025-01-01",
            init_status=500,
            observed_at=now - timedelta(days=120),
        ),
    ]

    def override_get_session():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as db:
        db.add_all(rows)
        db.commit()

    response = TestClient(that_app).get("/api/handshakes/observed-age-buckets")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_readings"] == 4
    assert next(
        bucket["count"]
        for bucket in payload["buckets"]
        if bucket["bucket"] == "90d+"
    ) == 1
    assert payload["servers_with_init_failure"] == 1

    print("PASS")