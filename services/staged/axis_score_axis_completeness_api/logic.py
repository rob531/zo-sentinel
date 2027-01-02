"""Axis completeness computation over the real application models."""
from __future__ import annotations

from collections import Counter
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


LEGAL_AXIS_NAMES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


def compute_axis_completeness(db: Session) -> Dict[str, Any]:
    """Return axis coverage for servers represented in the axis-score table."""
    legal_axes = set(LEGAL_AXIS_NAMES)
    rows = db.execute(
        select(McpServerRegistry.server_id, McpLlmAxisScore.axis_name)
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpLlmAxisScore.server_id,
        )
    ).all()

    server_axes: Dict[str, set[str]] = {}
    for server_id, axis_name in rows:
        if axis_name in legal_axes:
            server_axes.setdefault(server_id, set()).add(axis_name)

    axis_counts = [len(server_axes[server_id]) for server_id in server_axes]
    complete_servers = sum(count == len(LEGAL_AXIS_NAMES) for count in axis_counts)
    incomplete_servers = len(axis_counts) - complete_servers

    bucket_counts = Counter(axis_counts)
    buckets = [
        {"axis_count": axis_count, "count": int(bucket_counts[axis_count])}
        for axis_count in sorted(bucket_counts)
    ]

    missing_counts = {
        axis_name: sum(
            axis_name not in server_axes[server_id] for server_id in server_axes
        )
        for axis_name in LEGAL_AXIS_NAMES
    }
    missing_axis_top = [
        {"axis_name": axis_name, "missing_count": int(missing_count)}
        for axis_name, missing_count in sorted(
            missing_counts.items(),
            key=lambda item: (-item[1], LEGAL_AXIS_NAMES.index(item[0])),
        )
        if missing_count > 0
    ]

    return {
        "total_servers_scored": len(server_axes),
        "complete_servers": int(complete_servers),
        "incomplete_servers": int(incomplete_servers),
        "buckets": buckets,
        "missing_axis_top": missing_axis_top,
    }


def axis_completeness(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service router."""
    return compute_axis_completeness(db)


def get_axis_completeness(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service router."""
    return compute_axis_completeness(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session, sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add(McpServerRegistry(server_id="complete-server"))
        session.add(McpServerRegistry(server_id="partial-server"))
        for index, axis_name in enumerate(LEGAL_AXIS_NAMES):
            session.add(
                McpLlmAxisScore(
                    id=f"complete-{index}",
                    server_id="complete-server",
                    axis_name=axis_name,
                    model_version="test-model",
                )
            )
        for index, axis_name in enumerate(LEGAL_AXIS_NAMES[:3]):
            session.add(
                McpLlmAxisScore(
                    id=f"partial-{index}",
                    server_id="partial-server",
                    axis_name=axis_name,
                    model_version="test-model",
                )
            )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/scores/axis-completeness")
    def axis_completeness_endpoint(db: Session = Depends(get_session)):
        return compute_axis_completeness(db)

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/scores/axis-completeness")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers_scored"] == 2
    assert payload["complete_servers"] == 1
    assert payload["incomplete_servers"] == 1
    assert sum(bucket["count"] for bucket in payload["buckets"]) == 2
    print("PASS")