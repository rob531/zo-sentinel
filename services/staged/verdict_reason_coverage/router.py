"""HTTP surface for verdict reason coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

try:
    from .logic import get_verdict_reason_coverage as _get_reason_coverage
except ImportError:
    try:
        from .logic import verdict_reason_coverage as _get_reason_coverage
    except ImportError:
        from .logic import get_reason_coverage as _get_reason_coverage


router = APIRouter(prefix="/api/verdict", tags=["verdict"])


class VerdictCoverage(BaseModel):
    verdict: str | None
    server_count: int
    with_reasoning_count: int
    reasoning_coverage_pct: float
    mean_confidence: float | None


class ReasonCoverageResponse(BaseModel):
    verdicts: list[VerdictCoverage]
    total_servers: int


@router.get("/reason-coverage", response_model=ReasonCoverageResponse)
def get_reason_coverage(db: Session = Depends(get_session)) -> ReasonCoverageResponse:
    result = _get_reason_coverage(db)
    return ReasonCoverageResponse(**result)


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    McpServerRegistry.__table__.create(engine)
    db = TestingSession()
    db.add_all(
        [
            McpServerRegistry(
                server_id="trusted-with-reasoning",
                verdict="TRUSTED_GENERAL",
                verdict_reasoning="Evidence supports the trust assessment.",
                confidence=0.8,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="trusted-without-reasoning",
                verdict="TRUSTED_GENERAL",
                verdict_reasoning="",
                confidence=None,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="high-risk",
                verdict="HIGH_RISK",
                verdict_reasoning="Unresolved high-risk indicators.",
                confidence=0.6,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="unclassified",
                verdict="UNCLASSIFIED",
                verdict_reasoning="No assessment available.",
                confidence=0.4,
                risk_tier="MEDIUM",
            ),
        ]
    )
    db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/verdict/reason-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    trusted = next(
        item for item in payload["verdicts"]
        if item["verdict"] == "TRUSTED_GENERAL"
    )
    assert trusted["reasoning_coverage_pct"] == 50
    assert trusted["mean_confidence"] == 0.8
    print("PASS")