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

from .logic import source_tier_matrix

router = APIRouter(prefix="/api", tags=["registry"])


class TierCount(BaseModel):
    risk_tier: str
    count: int
    share: float


class SourceTierSummary(BaseModel):
    registry_source: str
    total: int
    tiers: list[TierCount]
    avg_trust_score: float | None


class MatrixTotals(BaseModel):
    servers: int
    distinct_sources: int


class SourceTierMatrixResponse(BaseModel):
    sources: list[SourceTierSummary]
    totals: MatrixTotals


@router.get(
    "/registry/source-tier-matrix",
    response_model=SourceTierMatrixResponse,
)
def get_source_tier_matrix(
    db: Session = Depends(get_session),
) -> SourceTierMatrixResponse:
    return SourceTierMatrixResponse(**source_tier_matrix(db))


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
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    rows = [
        McpServerRegistry(
            server_id="self-test-1",
            name="one",
            registry_source="registry-a",
            risk_tier="high",
            verdict="block",
            trust_score=90,
        ),
        McpServerRegistry(
            server_id="self-test-2",
            name="two",
            registry_source="registry-a",
            risk_tier="high",
            verdict="block",
            trust_score=80,
        ),
        McpServerRegistry(
            server_id="self-test-3",
            name="three",
            registry_source="registry-a",
            risk_tier="low",
            verdict="allow",
            trust_score=70,
        ),
        McpServerRegistry(
            server_id="self-test-4",
            name="four",
            registry_source="registry-b",
            risk_tier="medium",
            verdict="review",
            trust_score=60,
        ),
    ]
    with session_factory() as session:
        session.add_all(rows)
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    local_app = FastAPI()
    local_app.include_router(router)
    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/registry/source-tier-matrix")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["sources"]) == 2
        assert any(
            source["registry_source"] == "registry-a"
            and any(
                tier["risk_tier"] == "high" and tier["count"] == 2
                for tier in source["tiers"]
            )
            for source in payload["sources"]
        )
        assert payload["totals"]["servers"] == 4
        assert payload["totals"]["distinct_sources"] == 2

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()