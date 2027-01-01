"""HTTP surface for registry trust-score and risk-tier drift analysis."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import trust_score_tier_drift

router = APIRouter(prefix="/api", tags=["registry"])


class TrustScoreTierMismatch(BaseModel):
    server_id: str
    trust_score: float
    risk_tier: str


class TrustScoreTierDriftResponse(BaseModel):
    bands: list[dict[str, Any]]
    mismatch_count: int
    mismatches: list[TrustScoreTierMismatch]


@router.get(
    "/registry/trust-score-tier-drift",
    response_model=TrustScoreTierDriftResponse,
)
def get_trust_score_tier_drift(
    db: Session = Depends(get_session),
) -> TrustScoreTierDriftResponse:
    result = trust_score_tier_drift(db)

    if isinstance(result, dict):
        payload = result
    elif hasattr(result, "model_dump"):
        payload = result.model_dump()
    elif hasattr(result, "__dict__"):
        payload = result.__dict__
    else:
        payload = {
            "bands": [],
            "mismatch_count": 0,
            "mismatches": [],
        }

    return TrustScoreTierDriftResponse.model_validate(payload)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                McpServerRegistry(
                    server_id="drift-high-90",
                    trust_score=90,
                    risk_tier="HIGH_RISK_ISOLATED",
                    verdict="REVIEW",
                    last_assessed=now,
                ),
                McpServerRegistry(
                    server_id="drift-low-10",
                    trust_score=10,
                    risk_tier="TRUSTED_GENERAL",
                    verdict="ALLOW",
                    last_assessed=now,
                ),
                McpServerRegistry(
                    server_id="drift-mid-70",
                    trust_score=70,
                    risk_tier="TRUSTED_GENERAL",
                    verdict="REVIEW",
                    last_assessed=now,
                ),
                McpServerRegistry(
                    server_id="drift-mid-30",
                    trust_score=30,
                    risk_tier="HIGH_RISK_ISOLATED",
                    verdict="ALLOW",
                    last_assessed=now,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: TestSession()

    with TestClient(test_app) as client:
        response = client.get("/api/registry/trust-score-tier-drift")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["mismatch_count"] >= 2, body
        assert body["bands"], body
        assert any(
            "mismatch" in str(band).lower()
            for band in body["bands"]
        ), body
        assert len(body["mismatches"]) >= 2, body

    test_engine.dispose()
    print("PASS")