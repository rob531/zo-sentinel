"""HTTP surface for trust-score bands by registry source."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

try:
    from .logic import trust_score_band_by_source
except ImportError:
    try:
        from .logic import trust_score_bands as trust_score_band_by_source
    except ImportError:
        from .logic import get_trust_score_bands as trust_score_band_by_source


router = APIRouter(prefix="/api", tags=["trust-score-bands"])


class TrustScoreBand(BaseModel):
    band: str
    count: int
    sources: dict[str, int]


class UnscoredExample(BaseModel):
    server_id: str
    name: str | None = None
    registry_source: str | None = None


class TrustScoreBandsResponse(BaseModel):
    total: int
    scored: int
    unscored: int
    bands: list[TrustScoreBand]
    unscored_examples: list[UnscoredExample]
    verdict_mix: dict[str, int]


@router.get(
    "/registry/trust-score-bands",
    response_model=TrustScoreBandsResponse,
)
def get_trust_score_bands(
    db: Session = Depends(get_session),
) -> TrustScoreBandsResponse:
    return TrustScoreBandsResponse.parse_obj(trust_score_band_by_source(db))


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-1",
                    name="Low trust server",
                    registry_source="source-a",
                    trust_score=10,
                    verdict="review",
                    risk_tier="low",
                    last_assessed=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-2",
                    name="Medium trust server",
                    registry_source="source-b",
                    trust_score=45,
                    verdict="approved",
                    risk_tier="medium",
                    last_assessed=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-3",
                    name="High trust server",
                    registry_source="source-a",
                    trust_score=90,
                    verdict="approved",
                    risk_tier="low",
                    last_assessed=datetime.now(timezone.utc),
                ),
                McpServerRegistry(
                    server_id="self-test-4",
                    name="Unscored server",
                    registry_source="source-b",
                    trust_score=None,
                    verdict="unknown",
                    risk_tier="unknown",
                    last_assessed=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestingSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/registry/trust-score-bands")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert payload["unscored"] == 1
    assert len(payload["unscored_examples"]) == 1
    assert any(
        band["count"] == 1 and "0-20" in band["band"]
        for band in payload["bands"]
    )
    assert any(
        band["count"] == 1 and "80-100" in band["band"]
        for band in payload["bands"]
    )
    print("PASS")