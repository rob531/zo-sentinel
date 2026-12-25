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

from .logic import escalation_target_distribution

router = APIRouter(prefix="/api", tags=["axis"])


class EscalationTarget(BaseModel):
    escalated_to: str
    count: int
    distinct_servers: int
    distinct_axes: int


class EscalationTargetDistributionResponse(BaseModel):
    targets: list[EscalationTarget]
    total_escalations: int
    escalated_rows: int


@router.get(
    "/axis/scores/escalation-target-distribution",
    response_model=EscalationTargetDistributionResponse,
)
def get_escalation_target_distribution(
    db: Session = Depends(get_session),
) -> EscalationTargetDistributionResponse:
    distribution = escalation_target_distribution(db)
    return EscalationTargetDistributionResponse(**distribution)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(test_engine)
    session_factory = Session(bind=test_engine)

    def override_get_session():
        with session_factory as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with session_factory as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-a",
                    axis_name="security",
                    model_version="test-model",
                    escalated=True,
                    escalated_to="security-team",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-b",
                    axis_name="reliability",
                    model_version="test-model",
                    escalated=True,
                    escalated_to="security-team",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-c",
                    axis_name="security",
                    model_version="test-model",
                    escalated=True,
                    escalated_to=None,
                ),
                McpLlmAxisScore(
                    id=4,
                    server_id="server-d",
                    axis_name="quality",
                    model_version="test-model",
                    escalated=False,
                    escalated_to=None,
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get(
        "/api/axis/scores/escalation-target-distribution"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_escalations"] == 3
    assert payload["escalated_rows"] == 3

    targets = {target["escalated_to"]: target for target in payload["targets"]}
    assert targets["security-team"]["count"] == 2
    assert targets["security-team"]["distinct_servers"] == 2
    assert targets["unspecified"]["count"] == 1

    print("PASS")