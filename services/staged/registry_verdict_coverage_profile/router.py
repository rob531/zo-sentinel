"""HTTP surface for registry verdict coverage reporting."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import registry_verdict_coverage_profile

router = APIRouter(prefix="/api/registry", tags=["registry"])


class SourceCoverage(BaseModel):
    registry_source: str | None
    total: int
    scored: int
    unscored: int
    coverage_pct: float


class TierCount(BaseModel):
    risk_tier: str | None
    count: int


class VerdictCoverageResponse(BaseModel):
    as_of: str
    total_servers: int
    scored: int
    unscored: int
    coverage_pct: float
    by_source: list[SourceCoverage]
    by_tier: list[TierCount]


@router.get(
    "/verdict-coverage",
    response_model=VerdictCoverageResponse,
)
def get_verdict_coverage(
    db: Session = Depends(get_session),
) -> VerdictCoverageResponse:
    result: Any = registry_verdict_coverage_profile(db)
    if isinstance(result, Mapping):
        return VerdictCoverageResponse(**dict(result))
    return VerdictCoverageResponse.model_validate(result)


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
    test_session_factory = sessionmaker(bind=test_engine)

    def override_get_session():
        session = test_session_factory()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    seed_session = test_session_factory()
    seed_session.add_all(
        [
            McpServerRegistry(
                server_id="server-1",
                registry_source="source-a",
                risk_tier="high",
                verdict="malicious",
                confidence=0.9,
            ),
            McpServerRegistry(
                server_id="server-2",
                registry_source="source-a",
                risk_tier=None,
                verdict=None,
                confidence=None,
            ),
            McpServerRegistry(
                server_id="server-3",
                registry_source="source-b",
                risk_tier="medium",
                verdict="benign",
                confidence=0.8,
            ),
        ]
    )
    seed_session.commit()
    seed_session.close()

    with TestClient(test_app) as client:
        response = client.get("/api/registry/verdict-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 3
        assert payload["scored"] == 2
        assert payload["unscored"] == 1
        assert len(payload["by_source"]) == 2

    print("PASS")