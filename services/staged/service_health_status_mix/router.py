"""HTTP surface for the service health status-mix endpoint."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import service_health_status_mix

router = APIRouter(prefix="/api/service-health", tags=["service-health"])


class StaleService(BaseModel):
    service: str
    status: str
    age_seconds: float


class StatusMixResponse(BaseModel):
    total: int
    status_counts: dict[str, int]
    stale: list[StaleService]
    generated_at: datetime


@router.get("/status-mix", response_model=StatusMixResponse)
def get_status_mix(
    threshold_seconds: int = Query(300, ge=0),
    db: Session = Depends(get_session),
) -> StatusMixResponse:
    result = service_health_status_mix(db, threshold_seconds=threshold_seconds)
    return StatusMixResponse(**result)


if __name__ == "__main__":
    from datetime import timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with test_engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TABLE service_health ("
                "service VARCHAR PRIMARY KEY, "
                "status VARCHAR NOT NULL, "
                "last_heartbeat DATETIME NOT NULL, "
                "meta TEXT"
                ")"
            )
        )
        now = datetime.now(timezone.utc)
        connection.execute(
            text(
                "INSERT INTO service_health "
                "(service, status, last_heartbeat, meta) "
                "VALUES (:service, :status, :last_heartbeat, :meta)"
            ),
            [
                {
                    "service": "alpha",
                    "status": "healthy",
                    "last_heartbeat": now - timedelta(seconds=10),
                    "meta": None,
                },
                {
                    "service": "beta",
                    "status": "healthy",
                    "last_heartbeat": now - timedelta(seconds=20),
                    "meta": None,
                },
                {
                    "service": "gamma",
                    "status": "healthy",
                    "last_heartbeat": now - timedelta(hours=2),
                    "meta": None,
                },
                {
                    "service": "delta",
                    "status": "down",
                    "last_heartbeat": now - timedelta(seconds=5),
                    "meta": None,
                },
            ],
        )

    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router)

    response = TestClient(that_app).get("/api/service-health/status-mix")
    response.raise_for_status()
    payload = response.json()
    assert payload["total"] == 4
    assert payload["status_counts"].get("down") == 1
    assert any(item["service"] == "gamma" for item in payload["stale"])
    print("PASS")