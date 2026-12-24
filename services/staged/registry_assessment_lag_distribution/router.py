"""HTTP surface for registry assessment lag distribution."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import assessment_lag_distribution

router = APIRouter(prefix="/api", tags=["registry_assessment_lag_distribution"])


class RegistryAssessmentLagSource(BaseModel):
    registry_source: str
    assessed: int
    never_assessed: int
    buckets: dict[str, int]
    median_lag_seconds: Optional[float]


class RegistryAssessmentLagResponse(BaseModel):
    sources: list[RegistryAssessmentLagSource]
    total: int


@router.get(
    "/registry/assessment-lag",
    response_model=RegistryAssessmentLagResponse,
)
def get_registry_assessment_lag(
    db: Session = Depends(get_session),
) -> RegistryAssessmentLagResponse:
    payload = assessment_lag_distribution(db)
    return RegistryAssessmentLagResponse(**payload)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    local_app = FastAPI()
    local_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    McpServerRegistry.__table__.create(bind=engine)
    now = datetime.utcnow()

    with TestingSessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="lag-never",
                    registry_source="alpha",
                    first_seen=now - timedelta(days=40),
                    last_assessed=None,
                ),
                McpServerRegistry(
                    server_id="lag-two-days",
                    registry_source="alpha",
                    first_seen=now - timedelta(days=2),
                    last_assessed=now,
                ),
                McpServerRegistry(
                    server_id="lag-forty-days",
                    registry_source="alpha",
                    first_seen=now - timedelta(days=40),
                    last_assessed=now,
                ),
                McpServerRegistry(
                    server_id="lag-other-source",
                    registry_source="beta",
                    first_seen=now - timedelta(hours=1),
                    last_assessed=now,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/registry/assessment-lag")
        assert response.status_code == 200, response.text
        payload = response.json()
        alpha = next(
            source
            for source in payload["sources"]
            if source["registry_source"] == "alpha"
        )
        assert alpha["never_assessed"] == 1
        assert alpha["buckets"][">30d"] == 1

    print("PASS")