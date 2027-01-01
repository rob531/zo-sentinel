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

try:
    from .logic import confidence_null_rate as _confidence_null_rate
except ImportError:  # pragma: no cover - compatibility with older logic modules
    try:
        from .logic import get_confidence_null_rate as _confidence_null_rate
    except ImportError:  # pragma: no cover - compatibility with older logic modules
        from .logic import registry_confidence_null_rate as _confidence_null_rate


router = APIRouter(
    prefix="/api/registry/confidence-null-rate",
    tags=["registry"],
)


class TierConfidenceNullRate(BaseModel):
    risk_tier: str
    servers: int
    null_confidence: int
    null_rate: float
    mean_confidence: float | None


class ConfidenceNullRateResponse(BaseModel):
    servers_total: int
    tiers: list[TierConfidenceNullRate]
    overall_null_rate: float


@router.get("", response_model=ConfidenceNullRateResponse)
def get_confidence_null_rate(
    db: Session = Depends(get_session),
) -> ConfidenceNullRateResponse:
    result = _confidence_null_rate(db)
    if hasattr(result, "model_dump"):
        result = result.model_dump()
    elif hasattr(result, "dict"):
        result = result.dict()
    return ConfidenceNullRateResponse.model_validate(result)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    session = session_factory()
    try:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="self-test-high-null",
                    risk_tier="high",
                    confidence=None,
                    registry_source="self-test",
                    last_assessed=None,
                ),
                McpServerRegistry(
                    server_id="self-test-high-populated",
                    risk_tier="high",
                    confidence=0.8,
                    registry_source="self-test",
                    last_assessed=None,
                ),
                McpServerRegistry(
                    server_id="self-test-medium-one",
                    risk_tier="medium",
                    confidence=0.6,
                    registry_source="self-test",
                    last_assessed=None,
                ),
                McpServerRegistry(
                    server_id="self-test-medium-two",
                    risk_tier="medium",
                    confidence=0.4,
                    registry_source="self-test",
                    last_assessed=None,
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    response = TestClient(that_app).get("/api/registry/confidence-null-rate")
    assert response.status_code == 200
    payload = response.json()
    assert payload["servers_total"] == 4
    assert payload["overall_null_rate"] == 0.25

    high = next(tier for tier in payload["tiers"] if tier["risk_tier"] == "high")
    assert high["servers"] == 2
    assert high["null_confidence"] == 1
    assert high["null_rate"] == 0.5
    assert high["mean_confidence"] == 0.8

    medium = next(tier for tier in payload["tiers"] if tier["risk_tier"] == "medium")
    assert medium["servers"] == 2
    assert medium["null_confidence"] == 0
    assert medium["null_rate"] == 0.0
    assert medium["mean_confidence"] == 0.5

    print("PASS")


if __name__ == "__main__":
    _self_test()