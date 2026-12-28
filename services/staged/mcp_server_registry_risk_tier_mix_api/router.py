"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the staged risk-tier mix API.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import risk_tier_mix

router = APIRouter(prefix="/api/risk-tier", tags=["risk-tier"])


class RiskTierMixResponse(BaseModel):
    total: int
    null_count: int
    unassessed_note: str
    buckets: list[dict[str, Any]]
    cross_tab: dict[str, dict[str, int]]


@router.get("/mix")
def get_risk_tier_mix(db: Session = Depends(get_session)) -> dict[str, Any]:
    return risk_tier_mix(db)


if __name__ == "__main__":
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
    McpServerRegistry.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="selftest-critical-1",
                    name="Critical One",
                    risk_tier="CRITICAL",
                    registry_source="source-a",
                ),
                McpServerRegistry(
                    server_id="selftest-critical-2",
                    name="Critical Two",
                    risk_tier="CRITICAL",
                    registry_source="source-a",
                ),
                McpServerRegistry(
                    server_id="selftest-low-1",
                    name="Low One",
                    risk_tier="LOW",
                    registry_source="source-a",
                ),
                McpServerRegistry(
                    server_id="selftest-low-2",
                    name="Low Two",
                    risk_tier="LOW",
                    registry_source="source-b",
                ),
                McpServerRegistry(
                    server_id="selftest-null-1",
                    name="Unassayed",
                    risk_tier=None,
                    registry_source="source-b",
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/risk-tier/mix")
    assert response.status_code == 200, response.text
    payload = response.json()
    buckets = payload.get("buckets", payload.get("tiers", []))
    assert any(
        bucket.get("tier") == "CRITICAL" and bucket.get("count") == 2
        for bucket in buckets
    ), payload
    assert payload["null_count"] == 1, payload
    assert payload["unassessed_note"] == "Unassayed: not enough evidence yet", payload
    print("PASS")