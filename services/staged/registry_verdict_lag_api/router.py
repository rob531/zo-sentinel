"""HTTP surface for the registry verdict-lag API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry

try:
    from .logic import verdict_lag_report
except ImportError:
    try:
        from .logic import get_verdict_lag_report as verdict_lag_report
    except ImportError:
        try:
            from .logic import verdict_lag_distribution as verdict_lag_report
        except ImportError:
            from .logic import get_verdict_lag_distribution as verdict_lag_report


router = APIRouter(prefix="/api/registry/verdict-lag", tags=["registry"])


class VerdictLagBucket(BaseModel):
    lower_hours: float
    upper_hours: float
    count: int


class VerdictLagSource(BaseModel):
    registry_source: str | None = None
    count: int
    median_lag_hours: float | None = None


class VerdictLagResponse(BaseModel):
    bucket_hours: int
    buckets: list[VerdictLagBucket]
    by_source: list[VerdictLagSource]
    never_assessed: int
    total: int


@router.get("", response_model=VerdictLagResponse)
def get_verdict_lag(
    bucket_hours: int = Query(24, ge=1),
    db: Session = Depends(get_session),
) -> VerdictLagResponse:
    report = verdict_lag_report(db, bucket_hours)
    if hasattr(report, "model_dump"):
        report = report.model_dump()
    elif hasattr(report, "_asdict"):
        report = report._asdict()

    return VerdictLagResponse(
        bucket_hours=int(report["bucket_hours"]),
        buckets=[VerdictLagBucket(**bucket) for bucket in report["buckets"]],
        by_source=[VerdictLagSource(**source) for source in report["by_source"]],
        never_assessed=int(report["never_assessed"]),
        total=int(report["total"]),
    )


if __name__ == "__main__":
    from datetime import datetime, timedelta, timezone
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    test_app.dependency_overrides[get_session] = override_get_session

    base = datetime(2025, 1, 1, tzinfo=timezone.utc)
    rows = [
        McpServerRegistry(
            server_id="registry-test-1",
            name="one",
            first_seen=base,
            last_seen=base + timedelta(hours=30),
            last_assessed=base + timedelta(hours=2),
            verdict="safe",
            registry_source="seed",
        ),
        McpServerRegistry(
            server_id="registry-test-2",
            name="two",
            first_seen=base,
            last_seen=base + timedelta(hours=40),
            last_assessed=base + timedelta(hours=10),
            verdict="safe",
            registry_source="seed",
        ),
        McpServerRegistry(
            server_id="registry-test-3",
            name="three",
            first_seen=base,
            last_seen=base + timedelta(hours=50),
            last_assessed=base + timedelta(hours=30),
            verdict="risky",
            registry_source="catalog",
        ),
        McpServerRegistry(
            server_id="registry-test-4",
            name="four",
            first_seen=base,
            last_seen=base + timedelta(hours=60),
            last_assessed=base + timedelta(hours=70),
            verdict="risky",
            registry_source="catalog",
        ),
        McpServerRegistry(
            server_id="registry-test-5",
            name="five",
            first_seen=base,
            last_seen=base + timedelta(hours=60),
            verdict=None,
            registry_source="catalog",
        ),
    ]

    session = TestingSession()
    session.add_all(rows)
    session.commit()
    session.close()

    response = TestClient(test_app).get(
        "/api/registry/verdict-lag", params={"bucket_hours": 24}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 5, payload
    assert payload["never_assessed"] == 1, payload
    assert any(bucket["count"] > 0 for bucket in payload["buckets"]), payload
    print("PASS")