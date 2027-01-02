"""router.py -- escalation-path HTTP surface.

Exposes `router` and delegates the aggregation to the real ORM-backed logic
layer.  Intra-service imports are relative so the service can be promoted
between staged and active without rewriting imports.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_escalation_paths

router = APIRouter(prefix="/api/scores/escalation-paths", tags=["scores"])


class EscalatedServer(BaseModel):
    server_id: str
    name: str | None = None
    risk_tier: str | None = None


class EscalationPath(BaseModel):
    axis_name: str
    escalated_to: str
    escalated: bool
    count: int
    servers: list[EscalatedServer]


class EscalationPathsResponse(BaseModel):
    total_escalated: int
    paths: list[EscalationPath]


@router.get("", response_model=EscalationPathsResponse)
def get_escalation_path_response(
    db: Session = Depends(get_session),
) -> EscalationPathsResponse:
    result = get_escalation_paths(db)
    return EscalationPathsResponse.model_validate(result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpLlmAxisScore, McpServerRegistry

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    db = TestSession()
    db.add_all(
        [
            McpServerRegistry(
                server_id="server-escalated",
                name="Escalated Server",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="server-normal",
                name="Normal Server",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="server-unscored",
                name="Unscored Server",
                risk_tier="MEDIUM",
            ),
            McpLlmAxisScore(
                id=1,
                server_id="server-escalated",
                axis_name="privilege_escalation",
                label="critical",
                p_top=0.1,
                p_critical=0.8,
                p_danger=0.2,
                escalated=True,
                escalated_to="HIGH_RISK_ISOLATED",
                model_version="test-model",
            ),
            McpLlmAxisScore(
                id=2,
                server_id="server-normal",
                axis_name="privilege_escalation",
                label="normal",
                p_top=0.7,
                p_critical=0.1,
                p_danger=0.1,
                escalated=False,
                escalated_to=None,
                model_version="test-model",
            ),
        ]
    )
    db.commit()
    db.close()

    response = TestClient(test_app).get("/api/scores/escalation-paths")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_escalated"] == 1
    assert any(
        path["axis_name"] == "privilege_escalation"
        for path in payload["paths"]
    )
    print("PASS")