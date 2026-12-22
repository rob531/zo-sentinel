"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import source_risk_tier_matrix

router = APIRouter(
    prefix="/api/registry",
    tags=["registry"],
)


class SourceTierEntry(BaseModel):
    registry_source: str
    total: int
    tiers: dict[str, int]
    dominant_tier: str | None


class SourceRiskTierMatrixResponse(BaseModel):
    sources: list[SourceTierEntry]
    unclassified: int


@router.get(
    "/source-risk-tier-matrix",
    response_model=SourceRiskTierMatrixResponse,
)
def get_source_risk_tier_matrix(
    db: Session = Depends(get_session),
) -> SourceRiskTierMatrixResponse:
    result = source_risk_tier_matrix(db)
    return SourceRiskTierMatrixResponse(**result)


def _self_test() -> None:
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
    TestingSession = sessionmaker(bind=engine)

    session = TestingSession()
    session.add_all(
        [
            McpServerRegistry(
                server_id="self-test-1",
                registry_source="alpha",
                risk_tier="low",
                verdict="pass",
                trust_score=0.9,
            ),
            McpServerRegistry(
                server_id="self-test-2",
                registry_source="beta",
                risk_tier="medium",
                verdict="review",
                trust_score=0.7,
            ),
            McpServerRegistry(
                server_id="self-test-3",
                registry_source="gamma",
                risk_tier="high",
                verdict="fail",
                trust_score=0.2,
            ),
            McpServerRegistry(
                server_id="self-test-4",
                registry_source="alpha",
                risk_tier=None,
                verdict="unknown",
                trust_score=None,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/source-risk-tier-matrix")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["sources"]) == 3, payload
        alpha = next(
            source
            for source in payload["sources"]
            if source["registry_source"] == "alpha"
        )
        assert alpha["tiers"]["low"] == 1, payload
        assert payload["unclassified"] == 1, payload

    print("PASS")


if __name__ == "__main__":
    _self_test()