"""HTTP surface for the service health roster."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import health_roster_summary

router = APIRouter(prefix="/api", tags=["health"])


class HealthRosterService(BaseModel):
    service: str
    status: str
    age_seconds: int
    bucket: str


class HealthRosterResponse(BaseModel):
    total: int
    buckets: dict[str, int]
    services: list[HealthRosterService]


@router.get("/health/roster", response_model=HealthRosterResponse)
def get_health_roster(db: Session = Depends(get_session)) -> HealthRosterResponse:
    summary = health_roster_summary(db)
    return HealthRosterResponse(**summary)


if __name__ == "__main__":
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, DateTime, MetaData, String, Table, Text, create_engine, insert
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    metadata = MetaData()
    service_health = Table(
        "service_health",
        metadata,
        Column("service", String, primary_key=True),
        Column("last_heartbeat", DateTime, nullable=False),
        Column("status", String, nullable=False),
        Column("meta", Text),
    )

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.utcnow()
    with TestSession() as session:
        session.execute(
            insert(service_health),
            [
                {
                    "service": "alpha",
                    "last_heartbeat": now - timedelta(seconds=10),
                    "status": "alive",
                    "meta": "{}",
                },
                {
                    "service": "beta",
                    "last_heartbeat": now - timedelta(seconds=600),
                    "status": "degraded",
                    "meta": "{}",
                },
                {
                    "service": "gamma",
                    "last_heartbeat": now - timedelta(seconds=7200),
                    "status": "stale",
                    "meta": "{}",
                },
            ],
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/health/roster")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 3
    assert sum(payload["buckets"].values()) == 3
    assert payload["buckets"]["fresh"] == 1
    assert payload["buckets"]["aging"] == 1
    assert payload["buckets"]["stale"] == 1
    assert all(
        {"service", "status", "age_seconds", "bucket"} <= set(service)
        for service in payload["services"]
    )
    print("PASS")