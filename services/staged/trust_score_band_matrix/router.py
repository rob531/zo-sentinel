"""HTTP surface for the trust score band matrix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import trust_score_band_matrix


router = APIRouter(prefix="/api", tags=["trust-score-band-matrix"])


class BandResponse(BaseModel):
    band: str
    count: int
    by_tier: dict[str, int]


class SourceResponse(BaseModel):
    source: str
    bands: dict[str, int]


class TrustScoreBandMatrixResponse(BaseModel):
    bands: list[BandResponse]
    by_source: list[SourceResponse]
    unscored: int


@router.get(
    "/registry/trust-score-bands",
    response_model=TrustScoreBandMatrixResponse,
)
def get_trust_score_band_matrix(
    db: Session = Depends(get_session),
) -> TrustScoreBandMatrixResponse:
    return TrustScoreBandMatrixResponse(**trust_score_band_matrix(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-10",
                    registry_source="npm",
                    trust_score=10,
                    risk_tier="CAUTION_LIMITED",
                    confidence=1.0,
                    verdict="LOW_TRUST",
                ),
                McpServerRegistry(
                    server_id="self-test-35",
                    registry_source="npm",
                    trust_score=35,
                    risk_tier="CAUTION_LIMITED",
                    confidence=1.0,
                    verdict="CAUTION",
                ),
                McpServerRegistry(
                    server_id="self-test-55",
                    registry_source="pypi",
                    trust_score=55,
                    risk_tier="TRUSTED_GENERAL",
                    confidence=1.0,
                    verdict="MODERATE",
                ),
                McpServerRegistry(
                    server_id="self-test-75",
                    registry_source="pypi",
                    trust_score=75,
                    risk_tier="TRUSTED_GENERAL",
                    confidence=1.0,
                    verdict="TRUSTED",
                ),
                McpServerRegistry(
                    server_id="self-test-90",
                    registry_source="npm",
                    trust_score=90,
                    risk_tier="TRUSTED_GENERAL",
                    confidence=1.0,
                    verdict="TRUSTED",
                ),
                McpServerRegistry(
                    server_id="self-test-null",
                    registry_source="npm",
                    trust_score=None,
                    risk_tier="UNKNOWN",
                    confidence=0.0,
                    verdict="UNSCORED",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/registry/trust-score-bands")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert sum(band["count"] for band in payload["bands"]) == 5
    assert payload["unscored"] == 1
    assert any(
        band["band"] == "80-100" and band["count"] >= 1
        for band in payload["bands"]
    )
    print("PASS")