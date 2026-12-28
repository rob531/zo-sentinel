"""Logic for the MCP LLM axis-score escalation-paths service."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


PathKey = Tuple[str, bool, str]


def get_escalation_paths(db: Session) -> Dict[str, Any]:
    """Return escalation paths grouped by axis, escalation state, and target."""
    escalated_to = func.coalesce(McpLlmAxisScore.escalated_to, "NONE").label(
        "escalated_to"
    )

    grouped = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated,
            escalated_to,
            func.count(func.distinct(McpServerRegistry.server_id)).label("count"),
        )
        .join(
            McpServerRegistry,
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        )
        .group_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated,
            escalated_to,
        )
        .order_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated,
            escalated_to,
        )
    ).all()

    server_rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated,
            escalated_to,
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.risk_tier,
        )
        .join(
            McpServerRegistry,
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        )
        .order_by(
            McpLlmAxisScore.axis_name,
            McpLlmAxisScore.escalated,
            escalated_to,
            McpServerRegistry.server_id,
        )
    ).all()

    servers_by_path: Dict[PathKey, List[Dict[str, Any]]] = defaultdict(list)
    seen_servers: set[Tuple[PathKey, str]] = set()

    for axis_name, escalated, target, server_id, name, risk_tier in server_rows:
        key = (axis_name, bool(escalated), target)
        server_key = (key, server_id)
        if server_key in seen_servers:
            continue
        seen_servers.add(server_key)
        servers_by_path[key].append(
            {
                "server_id": server_id,
                "name": name,
                "risk_tier": risk_tier,
            }
        )

    paths: List[Dict[str, Any]] = []
    total_escalated = 0

    for axis_name, escalated, target, count in grouped:
        is_escalated = bool(escalated)
        path_count = int(count)
        key = (axis_name, is_escalated, target)
        paths.append(
            {
                "axis_name": axis_name,
                "escalated_to": target,
                "escalated": is_escalated,
                "count": path_count,
                "servers": servers_by_path.get(key, []),
            }
        )
        if is_escalated:
            total_escalated += path_count

    return {
        "total_escalated": total_escalated,
        "paths": paths,
    }


def _self_test() -> None:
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
    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = SessionLocal()

    db.add(
        McpServerRegistry(
            server_id="server-escalated",
            name="Escalated Server",
            risk_tier="HIGH",
        )
    )
    db.add(
        McpServerRegistry(
            server_id="server-normal",
            name="Normal Server",
            risk_tier="LOW",
        )
    )
    db.add(
        McpLlmAxisScore(
            id=1,
            axis_name="tool_poisoning",
            decision_rule_version="v1",
            escalated=True,
            escalated_to="HIGH_RISK_ISOLATED",
            label="tool poisoning",
            label_index=0,
            model_version="model-v1",
            p_critical=0.1,
            p_danger=0.2,
            p_top=0.7,
            probs=None,
            server_id="server-escalated",
        )
    )
    db.add(
        McpLlmAxisScore(
            id=2,
            axis_name="tool_poisoning",
            decision_rule_version="v1",
            escalated=False,
            escalated_to=None,
            label="tool poisoning",
            label_index=0,
            model_version="model-v1",
            p_critical=0.0,
            p_danger=0.1,
            p_top=0.9,
            probs=None,
            server_id="server-normal",
        )
    )
    db.commit()

    test_app = FastAPI()

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/scores/escalation-paths")
    def escalation_paths(session: Session = Depends(get_session)):
        return get_escalation_paths(session)

    with TestClient(test_app) as client:
        response = client.get("/api/scores/escalation-paths")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_escalated"] == 1
        assert any(
            path["axis_name"] == "tool_poisoning"
            and path["escalated"]
            and path["escalated_to"] == "HIGH_RISK_ISOLATED"
            for path in payload["paths"]
        )

    db.close()
    engine.dispose()


if __name__ == "__main__":
    _self_test()
    print("PASS")