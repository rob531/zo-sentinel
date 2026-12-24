"""router.py -- the service's HTTP surface (one concern, one file)."""
from __future__ import annotations

from collections.abc import Iterator

from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry, ServerIdentity

from .logic import identity_class_risk_tier_crosstab

router = APIRouter(prefix="/api", tags=["identity"])


class IdentityClassTier(BaseModel):
    identity_class: str
    total: int
    by_tier: dict[str, int]
    high_risk_share: float


class RiskTierCrosstabResponse(BaseModel):
    total_servers: int
    classes: list[IdentityClassTier]


@router.get(
    "/identity/risk-tier-crosstab",
    response_model=RiskTierCrosstabResponse,
)
def get_identity_class_risk_tier_crosstab(
    db: Session = Depends(get_session),
) -> RiskTierCrosstabResponse:
    payload = identity_class_risk_tier_crosstab(db)
    return RiskTierCrosstabResponse(**payload)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    ServerIdentity.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="test-server-1",
                    risk_tier="HIGH_RISK_ISOLATED",
                ),
                McpServerRegistry(
                    server_id="test-server-2",
                    risk_tier="TRUSTED_GENERAL",
                ),
                McpServerRegistry(
                    server_id="test-server-3",
                    risk_tier="CAUTION_LIMITED",
                ),
                ServerIdentity(
                    server_id="test-server-1",
                    base_key="vendor:test-server-1",
                    canonical_server_id="test-server-1",
                    identity_class="vendor",
                    identity_key="vendor:test-server-1",
                    rule="test-rule",
                ),
                ServerIdentity(
                    server_id="test-server-2",
                    base_key="vendor:test-server-2",
                    canonical_server_id="test-server-2",
                    identity_class="vendor",
                    identity_key="vendor:test-server-2",
                    rule="test-rule",
                ),
                ServerIdentity(
                    server_id="test-server-3",
                    base_key="individual:test-server-3",
                    canonical_server_id="test-server-3",
                    identity_class="individual",
                    identity_key="individual:test-server-3",
                    rule="test-rule",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()
    that_app.include_router(router)

    def override_get_session() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/identity/risk-tier-crosstab")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["classes"]) == 2
    vendor = next(
        item for item in payload["classes"] if item["identity_class"] == "vendor"
    )
    assert vendor["total"] == 2
    assert vendor["high_risk_share"] == 0.5
    print("PASS")