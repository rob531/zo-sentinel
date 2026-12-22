"""HTTP surface for the axis escalation-rate service."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

try:
    from .logic import axis_escalated_rate_by_source as _logic_service
except ImportError:
    _logic_service = None


router = APIRouter(prefix="/api/axis", tags=["axis"])

_ALLOWED_AXES = (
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


class AxisEscalation(BaseModel):
    axis_name: str
    total_rows: int
    escalated_rows: int
    escalated_ratio: float
    escalated_to: list[EscalatedTarget]


class RegistrySourceEscalation(BaseModel):
    registry_source: str
    total_rows: int
    escalated_rows: int
    escalated_ratio: float
    top_axis: str | None


class EscalationRateResponse(BaseModel):
    by_axis: list[AxisEscalation]
    by_registry_source: list[RegistrySourceEscalation]
    generated_at: str


def _calculate_escalation_rate(db: Session) -> dict[str, Any]:
    statement = (
        select(McpLlmAxisScore, McpServerRegistry)
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpLlmAxisScore.server_id,
        )
        .where(McpLlmAxisScore.axis_name.in_(_ALLOWED_AXES))
    )

    rows = db.execute(statement).all()

    axis_totals: Counter[str] = Counter()
    axis_escalated: Counter[str] = Counter()
    axis_targets: defaultdict[str, Counter[str]] = defaultdict(Counter)
    source_totals: Counter[str] = Counter()
    source_escalated: Counter[str] = Counter()
    source_axis_escalated: defaultdict[str, Counter[str]] = defaultdict(Counter)

    for score, registry in rows:
        axis_name = score.axis_name
        if axis_name not in _ALLOWED_AXES:
            continue

        source = registry.registry_source or "unknown"
        escalated = bool(score.escalated)

        axis_totals[axis_name] += 1
        source_totals[source] += 1

        if escalated:
            axis_escalated[axis_name] += 1
            source_escalated[source] += 1
            source_axis_escalated[source][axis_name] += 1
            if score.escalated_to is not None:
                axis_targets[axis_name][str(score.escalated_to)] += 1

    by_axis: list[dict[str, Any]] = []
    for axis_name in _ALLOWED_AXES:
        if axis_name not in axis_totals:
            continue
        total = axis_totals[axis_name]
        escalated_count = axis_escalated[axis_name]
        targets = [
            {"target": target, "count": count}
            for target, count in sorted(
                axis_targets[axis_name].items(),
                key=lambda item: (-item[1], item[0]),
            )
        ]
        by_axis.append(
            {
                "axis_name": axis_name,
                "total_rows": total,
                "escalated_rows": escalated_count,
                "escalated_ratio": escalated_count / total if total else 0.0,
                "escalated_to": targets,
            }
        )

    by_registry_source: list[dict[str, Any]] = []
    for source in sorted(source_totals):
        total = source_totals[source]
        escalated_count = source_escalated[source]
        axis_counts = source_axis_escalated[source]
        top_axis = None
        if axis_counts:
            top_axis = sorted(
                axis_counts.items(),
                key=lambda item: (-item[1], item[0]),
            )[0][0]
        by_registry_source.append(
            {
                "registry_source": source,
                "total_rows": total,
                "escalated_rows": escalated_count,
                "escalated_ratio": escalated_count / total if total else 0.0,
                "top_axis": top_axis,
            }
        )

    return {
        "by_axis": by_axis,
        "by_registry_source": by_registry_source,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/escalation-rate", response_model=EscalationRateResponse)
def get_escalation_rate(
    db: Session = Depends(get_session),
) -> EscalationRateResponse:
    if _logic_service is not None:
        result = _logic_service(db)
    else:
        result = _calculate_escalation_rate(db)
    return EscalationRateResponse.model_validate(result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=test_engine)
    McpLlmAxisScore.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    test_session = TestSession()

    test_session.add_all(
        [
            McpServerRegistry(
                server_id="server-1",
                registry_source="npm",
                risk_tier="high",
            ),
            McpServerRegistry(
                server_id="server-2",
                registry_source="github",
                risk_tier="medium",
            ),
            McpLlmAxisScore(
                id=1,
                server_id="server-1",
                axis_name="overall_risk",
                model_version="test-model",
                escalated=True,
                escalated_to="critical",
            ),
            McpLlmAxisScore(
                id=2,
                server_id="server-2",
                axis_name="auth_strength",
                model_version="test-model",
                escalated=False,
            ),
            McpLlmAxisScore(
                id=3,
                server_id="server-1",
                axis_name="capability_breadth",
                model_version="test-model",
                escalated=False,
            ),
        ]
    )
    test_session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: test_session

    response = TestClient(test_app).get("/api/axis/escalation-rate")
    assert response.status_code == 200
    payload = response.json()

    axes = {item["axis_name"]: item for item in payload["by_axis"]}
    assert axes["overall_risk"]["escalated_rows"] == 1
    assert axes["overall_risk"]["escalated_ratio"] == 1.0
    assert axes["auth_strength"]["escalated_ratio"] == 0.0
    assert payload["by_registry_source"]

    print("PASS")