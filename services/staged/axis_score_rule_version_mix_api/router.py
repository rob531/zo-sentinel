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
from app.models import McpLlmAxisScore

from .logic import rule_version_mix

router = APIRouter(prefix="/api", tags=["axis-score-rule-version-mix"])


class RuleVersionCount(BaseModel):
    version: str
    rows: int
    servers: int


class ModelVersionCount(BaseModel):
    version: str
    rows: int


class EscalationTarget(BaseModel):
    label: str
    count: int


class EscalationSummary(BaseModel):
    escalated_rows: int
    rate: float
    top_targets: list[EscalationTarget]


class RuleVersionMixResponse(BaseModel):
    total: int
    rule_versions: list[RuleVersionCount]
    model_versions: list[ModelVersionCount]
    escalation: EscalationSummary
    missing_rule_version_rows: int


@router.get(
    "/axis-scores/rule-version-mix",
    response_model=RuleVersionMixResponse,
)
def get_rule_version_mix(
    db: Session = Depends(get_session),
) -> RuleVersionMixResponse:
    return RuleVersionMixResponse(**rule_version_mix(db))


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
    McpLlmAxisScore.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as db:
        db.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-1",
                    axis_name="overall_risk",
                    decision_rule_version="v1",
                    model_version="model-a",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-2",
                    axis_name="auth_strength",
                    decision_rule_version="v1",
                    model_version="model-a",
                    escalated=True,
                    escalated_to="security-review",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-3",
                    axis_name="capability_breadth",
                    decision_rule_version="v2",
                    model_version="model-b",
                ),
                McpLlmAxisScore(
                    id=4,
                    server_id="server-1",
                    axis_name="data_sensitivity",
                    decision_rule_version="v2",
                    model_version="model-b",
                ),
                McpLlmAxisScore(
                    id=5,
                    server_id="server-2",
                    axis_name="network_egress",
                    decision_rule_version="v2",
                    model_version="model-b",
                ),
                McpLlmAxisScore(
                    id=6,
                    server_id="server-3",
                    axis_name="maintainer_trust",
                    decision_rule_version=None,
                    model_version="model-a",
                ),
            ]
        )
        db.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: TestingSession()

    with TestClient(that_app) as client:
        response = client.get("/api/axis-scores/rule-version-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 6
        assert len(payload["rule_versions"]) == 2
        assert payload["escalation"]["escalated_rows"] == 1
        assert payload["missing_rule_version_rows"] == 1

    print("PASS")