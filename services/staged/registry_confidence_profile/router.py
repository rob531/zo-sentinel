"""router.py -- the registry confidence profile HTTP surface."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import confidence_profile

router = APIRouter(prefix="/api/registry", tags=["registry"])


class VerdictConfidence(BaseModel):
    verdict: str
    count: int
    avg_confidence: float | None
    min_confidence: float | None
    max_confidence: float | None
    null_confidence: int


class ConfidenceBand(BaseModel):
    band: str
    count: int


class LowConfidenceSource(BaseModel):
    registry_source: str | None
    count: int


class ConfidenceProfileResponse(BaseModel):
    generated_at: datetime
    total_rows: int
    by_verdict: list[VerdictConfidence]
    bands: list[ConfidenceBand]
    low_confidence_by_source: list[LowConfidenceSource]


@router.get("/confidence-profile", response_model=ConfidenceProfileResponse)
def get_confidence_profile(
    db: Session = Depends(get_session),
) -> ConfidenceProfileResponse:
    return confidence_profile(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    SessionLocal = sessionmaker(bind=test_engine, expire_on_commit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="confidence-profile-trusted-1",
                    name="trusted-server-1",
                    verdict="TRUSTED_GENERAL",
                    confidence=0.9,
                    registry_source="internal",
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="confidence-profile-trusted-2",
                    name="trusted-server-2",
                    verdict="TRUSTED_GENERAL",
                    confidence=0.8,
                    registry_source="internal",
                    risk_tier="LOW",
                ),
                McpServerRegistry(
                    server_id="confidence-profile-high-risk",
                    name="high-risk-server",
                    verdict="HIGH_RISK",
                    confidence=0.2,
                    registry_source="scan",
                    risk_tier="HIGH",
                ),
                McpServerRegistry(
                    server_id="confidence-profile-null",
                    name="unknown-server",
                    verdict="HIGH_RISK",
                    confidence=None,
                    registry_source="manual",
                    risk_tier="MEDIUM",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/confidence-profile")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_rows"] == 4
        assert len({row["verdict"] for row in payload["by_verdict"]}) == 2
        assert any(
            row["verdict"] == "HIGH_RISK" and row["null_confidence"] == 1
            for row in payload["by_verdict"]
        )
        assert sum(row["count"] for row in payload["bands"]) == 4

    test_engine.dispose()
    print("PASS")