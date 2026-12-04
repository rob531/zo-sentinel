"""Logic layer for the axis scoring lineage API."""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


AXIS_NAMES = {
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
}


class AxisLineageResponse(BaseModel):
    axis_name: str
    distinct_model_versions: List[str]
    distinct_rule_versions: List[str]
    distinct_adapter_sha256: List[str]
    row_count: int
    latest_scored_at: Optional[str]


class ServerAxisEntry(BaseModel):
    axis_name: str
    label: Optional[str]
    label_index: Optional[int]
    p_top: float
    p_critical: Optional[float]
    p_danger: Optional[float]
    escalated: bool
    escalated_to: Optional[str]
    decision_rule_version: Optional[str]
    model_version: Optional[str]
    adapter_sha256: Optional[str]
    scored_at: Optional[str]
    is_latest: bool


class ServerAxisLineageResponse(BaseModel):
    server_id: str
    server_name: Optional[str]
    risk_tier: Optional[str]
    axes: List[ServerAxisEntry]


def _iso8601(value: object) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def _scored_at_key(value: object) -> tuple:
    if value is None:
        return (0, 0.0)
    if isinstance(value, datetime):
        return (1, value.timestamp())
    return (1, str(value))


def _validate_axis_name(axis_name: str) -> str:
    if axis_name not in AXIS_NAMES:
        raise HTTPException(status_code=400, detail="Unsupported axis name")
    return axis_name


def get_axis_lineage(db: Session, axis_name: str) -> AxisLineageResponse:
    """Return model and decision-rule lineage for one whitelisted axis."""
    _validate_axis_name(axis_name)

    rows = db.execute(
        select(
            McpLlmAxisScore.model_version,
            McpLlmAxisScore.decision_rule_version,
            McpLlmAxisScore.adapter_sha256,
            McpLlmAxisScore.scored_at,
        ).where(McpLlmAxisScore.axis_name == axis_name)
    ).all()

    model_versions = sorted(
        {
            str(row.model_version)
            for row in rows
            if row.model_version is not None
        }
    )
    rule_versions = sorted(
        {
            str(row.decision_rule_version)
            for row in rows
            if row.decision_rule_version is not None
        }
    )
    adapter_hashes = sorted(
        {
            str(row.adapter_sha256)
            for row in rows
            if row.adapter_sha256 is not None
        }
    )

    latest = max(
        (row.scored_at for row in rows if row.scored_at is not None),
        key=_scored_at_key,
        default=None,
    )

    return AxisLineageResponse(
        axis_name=axis_name,
        distinct_model_versions=model_versions,
        distinct_rule_versions=rule_versions,
        distinct_adapter_sha256=adapter_hashes,
        row_count=len(rows),
        latest_scored_at=_iso8601(latest),
    )


def get_server_axis_lineage(
    db: Session, server_id: str
) -> ServerAxisLineageResponse:
    """Return every scoring row for a server, marking the newest row per axis."""
    rows = db.execute(
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
            McpLlmAxisScore.p_top,
            McpLlmAxisScore.p_critical,
            McpLlmAxisScore.p_danger,
            McpLlmAxisScore.escalated,
            McpLlmAxisScore.escalated_to,
            McpLlmAxisScore.decision_rule_version,
            McpLlmAxisScore.model_version,
            McpLlmAxisScore.adapter_sha256,
            McpLlmAxisScore.scored_at,
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpLlmAxisScore.server_id,
        )
        .where(McpLlmAxisScore.server_id == server_id)
        .order_by(
            McpLlmAxisScore.axis_name.asc(),
            McpLlmAxisScore.scored_at.desc(),
        )
    ).all()

    server_name: Optional[str] = None
    risk_tier: Optional[str] = None
    latest_by_axis: Dict[str, object] = {}

    for row in rows:
        if server_name is None and row.name is not None:
            server_name = row.name
        if risk_tier is None and row.risk_tier is not None:
            risk_tier = row.risk_tier

        current = latest_by_axis.get(row.axis_name)
        if current is None or _scored_at_key(row.scored_at) > _scored_at_key(current):
            latest_by_axis[row.axis_name] = row.scored_at

    entries: List[ServerAxisEntry] = []
    for row in rows:
        entries.append(
            ServerAxisEntry(
                axis_name=row.axis_name,
                label=row.label,
                label_index=row.label_index,
                p_top=float(row.p_top) if row.p_top is not None else 0.0,
                p_critical=(
                    float(row.p_critical) if row.p_critical is not None else None
                ),
                p_danger=(
                    float(row.p_danger) if row.p_danger is not None else None
                ),
                escalated=bool(row.escalated),
                escalated_to=row.escalated_to,
                decision_rule_version=row.decision_rule_version,
                model_version=row.model_version,
                adapter_sha256=row.adapter_sha256,
                scored_at=_iso8601(row.scored_at),
                is_latest=(
                    row.scored_at is not None
                    and latest_by_axis.get(row.axis_name) == row.scored_at
                ),
            )
        )

    return ServerAxisLineageResponse(
        server_id=server_id,
        server_name=server_name,
        risk_tier=risk_tier,
        axes=entries,
    )


router = APIRouter(prefix="/api")


@router.get("/axis/{axis_name}/lineage", response_model=AxisLineageResponse)
def axis_lineage(
    axis_name: str, db: Session = Depends(get_session)
) -> AxisLineageResponse:
    return get_axis_lineage(db, axis_name)


@router.get(
    "/server/{server_id}/axis-lineage",
    response_model=ServerAxisLineageResponse,
)
def server_axis_lineage(
    server_id: str, db: Session = Depends(get_session)
) -> ServerAxisLineageResponse:
    return get_server_axis_lineage(db, server_id)


def _self_test() -> None:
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
    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with SessionLocal() as session:
        session.add(McpServerRegistry(server_id="A", name="Server A", risk_tier="high"))
        session.add(McpServerRegistry(server_id="B", name="Server B", risk_tier="low"))
        session.add(McpServerRegistry(server_id="C", name="Server C", risk_tier="unknown"))
        session.add(
            McpLlmAxisScore(
                id=1,
                server_id="A",
                axis_name="overall_risk",
                label="critical",
                label_index=3,
                p_top=0.8,
                p_critical=0.8,
                p_danger=0.1,
                escalated=True,
                escalated_to="security",
                decision_rule_version="rule-v1",
                model_version="v1",
                adapter_sha256="hash-v1",
                scored_at=datetime(2024, 1, 1, 12, 0, 0),
            )
        )
        session.add(
            McpLlmAxisScore(
                id=2,
                server_id="A",
                axis_name="overall_risk",
                label="high",
                label_index=2,
                p_top=0.7,
                p_critical=0.4,
                p_danger=0.3,
                escalated=False,
                escalated_to=None,
                decision_rule_version="rule-v2",
                model_version="v2",
                adapter_sha256="hash-v2",
                scored_at=datetime(2024, 2, 1, 12, 0, 0),
            )
        )
        session.add(
            McpLlmAxisScore(
                id=3,
                server_id="B",
                axis_name="overall_risk",
                label="low",
                label_index=0,
                p_top=0.2,
                p_critical=0.1,
                p_danger=0.1,
                escalated=False,
                escalated_to=None,
                decision_rule_version="rule-v1",
                model_version="v1",
                adapter_sha256="hash-v1",
                scored_at=datetime(2024, 1, 2, 12, 0, 0),
            )
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/axis/overall_risk/lineage")
        assert response.status_code == 200
        body = response.json()
        assert body["row_count"] == 3
        assert body["distinct_model_versions"] == ["v1", "v2"]

        response = client.get("/api/server/A/axis-lineage")
        assert response.status_code == 200
        axes = response.json()["axes"]
        assert len(axes) == 2
        assert any(
            axis["model_version"] == "v2" and axis["is_latest"] is True
            for axis in axes
        )
        assert any(
            axis["model_version"] == "v1" and axis["is_latest"] is False
            for axis in axes
        )

        response = client.get("/api/server/C/axis-lineage")
        assert response.status_code == 200
        assert response.json()["axes"] == []

        response = client.get("/api/axis/not_an_axis/lineage")
        assert response.status_code == 400

    print("PASS")


if __name__ == "__main__":
    _self_test()