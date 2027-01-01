"""Logic for the server-axis coverage gap service."""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


VALID_AXES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


def server_axis_coverage_gap(db: Session) -> Dict[str, Any]:
    """Return axis coverage statistics for the server registry."""
    registry_rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
            func.count(func.distinct(McpLlmAxisScore.axis_name)).label(
                "axes_present_count"
            ),
        )
        .outerjoin(
            McpLlmAxisScore,
            and_(
                McpLlmAxisScore.server_id == McpServerRegistry.server_id,
                McpLlmAxisScore.axis_name.in_(VALID_AXES),
            ),
        )
        .group_by(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
    ).all()

    axis_rows = db.execute(
        select(McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name)
        .where(McpLlmAxisScore.axis_name.in_(VALID_AXES))
        .distinct()
    ).all()

    axes_by_server: Dict[str, set[str]] = {}
    for server_id, axis_name in axis_rows:
        axes_by_server.setdefault(server_id, set()).add(axis_name)

    server_rows: list[Dict[str, Any]] = []
    for server_id, name, risk_tier, axes_present_count in registry_rows:
        axes_present = sorted(
            axes_by_server.get(server_id, set()),
            key=VALID_AXES.index,
        )
        axes_missing = [axis for axis in VALID_AXES if axis not in axes_present]
        server_rows.append(
            {
                "server_id": server_id,
                "name": name,
                "risk_tier": risk_tier,
                "axes_present": axes_present,
                "axes_missing": axes_missing,
                "missing_count": len(axes_missing),
                "axes_present_count": int(axes_present_count or 0),
            }
        )

    total_servers = len(server_rows)
    complete_servers = sum(
        1 for row in server_rows if row["axes_present_count"] >= len(VALID_AXES)
    )
    incomplete_servers = total_servers - complete_servers
    coverage_pct = (
        round((complete_servers / total_servers) * 100, 2)
        if total_servers
        else 0.0
    )

    missing_by_axis = {axis: 0 for axis in VALID_AXES}
    for row in server_rows:
        for axis in row["axes_missing"]:
            missing_by_axis[axis] += 1

    worst_servers = sorted(
        (row for row in server_rows if row["missing_count"] > 0),
        key=lambda row: (-row["missing_count"], row["server_id"]),
    )[:25]

    return {
        "total_servers": total_servers,
        "complete_servers": complete_servers,
        "incomplete_servers": incomplete_servers,
        "coverage_pct": coverage_pct,
        "missing_by_axis": missing_by_axis,
        "worst_servers": [
            {
                "server_id": row["server_id"],
                "name": row["name"],
                "risk_tier": row["risk_tier"],
                "axes_present": row["axes_present"],
                "axes_missing": row["axes_missing"],
                "missing_count": row["missing_count"],
            }
            for row in worst_servers
        ],
    }


def get_server_axis_coverage_gap(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the getter naming convention."""
    return server_axis_coverage_gap(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)

    local_app = FastAPI()

    @local_app.get("/api/scoring/server-axis-coverage")
    def server_axis_coverage_endpoint(db: Session = Depends(get_session)):
        return server_axis_coverage_gap(db)

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    local_app.dependency_overrides[get_session] = override_get_session

    with SessionLocal() as session:
        session.add(
            McpServerRegistry(
                server_id="complete-server",
                name="Complete Server",
                risk_tier="low",
            )
        )
        session.add(
            McpServerRegistry(
                server_id="incomplete-server",
                name="Incomplete Server",
                risk_tier="high",
            )
        )
        session.flush()

        for index, axis in enumerate(VALID_AXES, start=1):
            session.add(
                McpLlmAxisScore(
                    id=index,
                    server_id="complete-server",
                    axis_name=axis,
                    model_version="self-test",
                )
            )

        for index, axis in enumerate(VALID_AXES[:2], start=100):
            session.add(
                McpLlmAxisScore(
                    id=index,
                    server_id="incomplete-server",
                    axis_name=axis,
                    model_version="self-test",
                )
            )
        session.commit()

    with TestClient(local_app) as client:
        response = client.get("/api/scoring/server-axis-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["incomplete_servers"] == 1
        incomplete = next(
            row
            for row in payload["worst_servers"]
            if row["server_id"] == "incomplete-server"
        )
        assert len(incomplete["axes_missing"]) == 5
        assert 0 <= payload["coverage_pct"] <= 100

    print("PASS")