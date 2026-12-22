"""logic.py -- escalation-rate computation over the real application models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


class EscalatedTarget(BaseModel):
    target: str
    count: int


class AxisEscalationRate(BaseModel):
    axis_name: str
    total_rows: int
    escalated_rows: int
    escalated_ratio: float
    escalated_to: List[EscalatedTarget]


class RegistryEscalationRate(BaseModel):
    registry_source: str
    total_rows: int
    escalated_rows: int
    escalated_ratio: float
    top_axis: Optional[str]


class EscalationRateResponse(BaseModel):
    by_axis: List[AxisEscalationRate]
    by_registry_source: List[RegistryEscalationRate]
    generated_at: str


def _is_escalated(value: object) -> bool:
    return bool(value)


def compute_escalation_rate(db: Session) -> EscalationRateResponse:
    """Compute axis and registry-source escalation rates from joined score rows."""
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated,
            McpLlmAxisScore.escalated_to,
            McpServerRegistry.registry_source,
        )
        .join(
            McpServerRegistry,
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        )
        .where(McpLlmAxisScore.axis_name.in_(AXES))
    ).all()

    axis_totals: Dict[str, int] = {}
    axis_escalated: Dict[str, int] = {}
    axis_targets: Dict[str, Dict[str, int]] = {}
    registry_totals: Dict[str, int] = {}
    registry_escalated: Dict[str, int] = {}
    registry_axis_escalated: Dict[str, Dict[str, int]] = {}

    for axis_name, escalated, escalated_to, registry_source in rows:
        axis = axis_name or "unknown"
        source = registry_source or "unknown"

        axis_totals[axis] = axis_totals.get(axis, 0) + 1
        registry_totals[source] = registry_totals.get(source, 0) + 1
        registry_axis_escalated.setdefault(source, {})

        if _is_escalated(escalated):
            axis_escalated[axis] = axis_escalated.get(axis, 0) + 1
            registry_escalated[source] = registry_escalated.get(source, 0) + 1
            registry_axis_escalated[source][axis] = (
                registry_axis_escalated[source].get(axis, 0) + 1
            )

            if escalated_to is not None:
                target = str(escalated_to)
                targets = axis_targets.setdefault(axis, {})
                targets[target] = targets.get(target, 0) + 1

    by_axis: List[AxisEscalationRate] = []
    for axis in AXES:
        total = axis_totals.get(axis, 0)
        escalated_count = axis_escalated.get(axis, 0)
        targets = [
            EscalatedTarget(target=target, count=count)
            for target, count in sorted(axis_targets.get(axis, {}).items())
        ]
        by_axis.append(
            AxisEscalationRate(
                axis_name=axis,
                total_rows=total,
                escalated_rows=escalated_count,
                escalated_ratio=(escalated_count / total) if total else 0.0,
                escalated_to=targets,
            )
        )

    by_registry_source: List[RegistryEscalationRate] = []
    for source in sorted(registry_totals):
        total = registry_totals[source]
        escalated_count = registry_escalated.get(source, 0)
        axis_counts = registry_axis_escalated.get(source, {})
        top_axis = None
        if axis_counts:
            top_axis = sorted(
                axis_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )[0][0]
        by_registry_source.append(
            RegistryEscalationRate(
                registry_source=source,
                total_rows=total,
                escalated_rows=escalated_count,
                escalated_ratio=(escalated_count / total) if total else 0.0,
                top_axis=top_axis,
            )
        )

    return EscalationRateResponse(
        by_axis=by_axis,
        by_registry_source=by_registry_source,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )


router = APIRouter(prefix="/api")


@router.get("/axis/escalation-rate", response_model=EscalationRateResponse)
def axis_escalation_rate(db: Session = Depends(get_session)) -> EscalationRateResponse:
    return compute_escalation_rate(db)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as db:
        db.add_all(
            [
                McpServerRegistry(
                    server_id="server-a",
                    registry_source="npm",
                    risk_tier="high",
                ),
                McpServerRegistry(
                    server_id="server-b",
                    registry_source="pypi",
                    risk_tier="low",
                ),
            ]
        )
        db.flush()
        db.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-a",
                    axis_name="overall_risk",
                    model_version="test-model",
                    escalated=True,
                    escalated_to="critical",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-b",
                    axis_name="auth_strength",
                    model_version="test-model",
                    escalated=False,
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-b",
                    axis_name="capability_breadth",
                    model_version="test-model",
                    escalated=False,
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
    with TestClient(test_app) as client:
        response = client.get("/api/axis/escalation-rate")
        assert response.status_code == 200
        payload = response.json()
        axes = {item["axis_name"]: item for item in payload["by_axis"]}
        assert axes["overall_risk"]["escalated_rows"] == 1
        assert axes["overall_risk"]["escalated_ratio"] == 1.0
        assert axes["auth_strength"]["escalated_rows"] == 0
        assert axes["auth_strength"]["escalated_ratio"] == 0.0
        assert payload["by_registry_source"]

    print("PASS")


if __name__ == "__main__":
    _self_test()