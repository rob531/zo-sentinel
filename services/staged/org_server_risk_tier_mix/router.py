"""HTTP surface for organization server risk-tier mix."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import risk_tier_mix

router = APIRouter(prefix="/api", tags=["org-server-risk-tier-mix"])


class RiskTierMixResponse(BaseModel):
    org_id: int
    total_servers: int
    tiers: dict[str, int]
    recently_assessed_24h: int


@router.get(
    "/orgs/{org_id}/risk-tier-mix",
    response_model=RiskTierMixResponse,
)
def get_risk_tier_mix(
    org_id: int,
    db: Session = Depends(get_session),
) -> RiskTierMixResponse:
    result = risk_tier_mix(db, org_id)
    return RiskTierMixResponse(**result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session():
        return object()

    that_app.dependency_overrides[get_session] = override_get_session

    def fake_risk_tier_mix(db, org_id):
        return {
            "org_id": org_id,
            "total_servers": 1,
            "tiers": {"TRUSTED_GENERAL": 1},
            "recently_assessed_24h": 1,
        }

    import sys

    module = sys.modules[__name__]
    original_risk_tier_mix = module.risk_tier_mix
    module.risk_tier_mix = fake_risk_tier_mix
    try:
        response = TestClient(that_app).get("/api/orgs/1/risk-tier-mix")
        assert response.status_code == 200
        assert response.json()["total_servers"] == 1
        assert sum(response.json()["tiers"].values()) == 1
        assert response.json()["recently_assessed_24h"] == 1
    finally:
        module.risk_tier_mix = original_risk_tier_mix

    print("PASS")