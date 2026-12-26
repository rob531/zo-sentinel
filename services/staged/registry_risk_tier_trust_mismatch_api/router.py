"""HTTP surface for registry risk-tier and trust-score mismatch reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import tier_trust_mismatch

router = APIRouter(prefix="/api", tags=["registry"])


class TierTrustCount(BaseModel):
    risk_tier: str
    trust_band: str
    count: int


class TierTrustMismatchSample(BaseModel):
    server_id: str
    name: str | None
    risk_tier: str | None
    trust_score: float | None
    verdict: str | None


class TierTrustMismatchResponse(BaseModel):
    mismatch_count: int
    by_tier: list[TierTrustCount]
    samples: list[TierTrustMismatchSample]


@router.get(
    "/registry/tier-trust-mismatch",
    response_model=TierTrustMismatchResponse,
)
def get_tier_trust_mismatch(
    db: Session = Depends(get_session),
) -> TierTrustMismatchResponse:
    result = tier_trust_mismatch(db)
    return TierTrustMismatchResponse(
        mismatch_count=result["mismatch_count"],
        by_tier=result["by_tier"],
        samples=result["samples"],
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="consistent-low",
                    name="Consistent Low",
                    risk_tier="LOW",
                    trust_score=20,
                    verdict="APPROVED",
                ),
                McpServerRegistry(
                    server_id="consistent-high",
                    name="Consistent High",
                    risk_tier="HIGH",
                    trust_score=75,
                    verdict="APPROVED",
                ),
                McpServerRegistry(
                    server_id="mismatch-medium",
                    name="Mismatch Medium",
                    risk_tier="LOW",
                    trust_score=45,
                    verdict="REVIEW",
                ),
                McpServerRegistry(
                    server_id="mismatch-critical",
                    name="Mismatch Critical",
                    risk_tier="MEDIUM",
                    trust_score=90,
                    verdict="BLOCKED",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/registry/tier-trust-mismatch")

    assert response.status_code == 200
    payload = response.json()
    assert payload["mismatch_count"] == 2
    sample_ids = {sample["server_id"] for sample in payload["samples"]}
    assert "mismatch-medium" in sample_ids
    assert "mismatch-critical" in sample_ids
    print("PASS")