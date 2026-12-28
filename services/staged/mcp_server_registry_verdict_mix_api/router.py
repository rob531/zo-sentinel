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

from .logic import verdict_mix

router = APIRouter(prefix="/api/registry", tags=["registry"])


class VerdictCount(BaseModel):
    verdict: str | None
    count: int
    share: float


class ConfidenceBand(BaseModel):
    band: str
    count: int


class VerdictMixResponse(BaseModel):
    verdicts: list[VerdictCount]
    total: int
    confidence_bands: list[ConfidenceBand]


@router.get("/verdict-mix", response_model=VerdictMixResponse)
def get_verdict_mix(db: Session = Depends(get_session)) -> VerdictMixResponse:
    return VerdictMixResponse(**verdict_mix(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpServerRegistry

    that_app = FastAPI()
    that_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()

    session.add_all(
        [
            McpServerRegistry(
                server_id="self-test-1",
                verdict="trusted",
                confidence=0.90,
            ),
            McpServerRegistry(
                server_id="self-test-2",
                verdict="trusted",
                confidence=0.70,
            ),
            McpServerRegistry(
                server_id="self-test-3",
                verdict="risky",
                confidence=0.20,
            ),
        ]
    )
    session.commit()

    def override_get_session():
        yield session

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/registry/verdict-mix")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["verdicts"]) == 2
        assert payload["total"] == 3
        assert sum(band["count"] for band in payload["confidence_bands"]) == 3

    session.close()
    engine.dispose()
    print("PASS")