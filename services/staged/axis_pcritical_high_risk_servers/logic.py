"""logic.py -- highest critical-risk server computation over the real data layer."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


DEFAULT_LIMIT = 25
MAX_LIMIT = 200
OVERALL_RISK_AXIS = "overall_risk"


def _as_float(value: Any) -> float:
    return float(value) if value is not None else 0.0


def _as_optional_string(value: Any) -> str | None:
    return None if value is None else str(value)


def _as_timestamp(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def query_highest_risk_servers(db: Session, limit: int = DEFAULT_LIMIT) -> List[Dict[str, Any]]:
    """Return the highest-scoring servers on the overall_risk axis."""
    bounded_limit = max(0, min(int(limit), MAX_LIMIT))

    statement = (
        select(McpLlmAxisScore, McpServerRegistry)
        .join(
            McpServerRegistry,
            McpLlmAxisScore.server_id == McpServerRegistry.server_id,
        )
        .where(McpLlmAxisScore.axis_name == OVERALL_RISK_AXIS)
        .order_by(
            McpLlmAxisScore.p_critical.desc(),
            McpLlmAxisScore.p_top.desc(),
        )
        .limit(bounded_limit)
    )

    rows = db.execute(statement).all()
    servers: List[Dict[str, Any]] = []

    for score, registry in rows:
        servers.append(
            {
                "server_id": str(score.server_id),
                "name": _as_optional_string(registry.name),
                "risk_tier": _as_optional_string(registry.risk_tier),
                "p_critical": _as_float(score.p_critical),
                "p_top": _as_float(score.p_top),
                "p_danger": _as_float(score.p_danger),
                "escalated": bool(score.escalated),
                "escalated_to": _as_optional_string(score.escalated_to),
                "decision_rule_version": _as_optional_string(score.decision_rule_version),
                "model_version": _as_optional_string(score.model_version),
                "scored_at": _as_timestamp(score.scored_at),
            }
        )

    return servers


def highest_risk_servers(db: Session, limit: int = DEFAULT_LIMIT) -> List[Dict[str, Any]]:
    """Return the ranked overall_risk server rows."""
    return query_highest_risk_servers(db, limit)


def highest_risk_response(db: Session, limit: int = DEFAULT_LIMIT) -> Dict[str, Any]:
    """Return the complete highest-risk response payload."""
    servers = query_highest_risk_servers(db, limit)
    return {"count": len(servers), "servers": servers}


def highest_risk_servers_dependency(
    db: Session = Depends(get_session),
    limit: int = DEFAULT_LIMIT,
) -> Dict[str, Any]:
    """FastAPI dependency-compatible response builder."""
    return highest_risk_response(db, limit)


if __name__ == "__main__":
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
    Session = sessionmaker(bind=engine)

    with Session() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="srv-high", name="High", risk_tier="critical"),
                McpServerRegistry(server_id="srv-mid", name="Mid", risk_tier="high"),
                McpServerRegistry(server_id="srv-low", name="Low", risk_tier="medium"),
                McpServerRegistry(server_id="srv-distractor", name="Distractor", risk_tier="critical"),
            ]
        )
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="srv-high",
                    axis_name="overall_risk",
                    p_critical=0.9,
                    p_top=0.95,
                    p_danger=0.8,
                    escalated=True,
                    escalated_to="review",
                    decision_rule_version="v1",
                    model_version="m1",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="srv-mid",
                    axis_name="overall_risk",
                    p_critical=0.5,
                    p_top=0.6,
                    p_danger=0.4,
                    escalated=False,
                    decision_rule_version="v1",
                    model_version="m1",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="srv-low",
                    axis_name="overall_risk",
                    p_critical=0.1,
                    p_top=0.2,
                    p_danger=0.1,
                    escalated=False,
                    decision_rule_version="v1",
                    model_version="m1",
                ),
                McpLlmAxisScore(
                    id=4,
                    server_id="srv-distractor",
                    axis_name="auth_strength",
                    p_critical=0.99,
                    p_top=0.99,
                    p_danger=0.99,
                    escalated=False,
                    decision_rule_version="v1",
                    model_version="m1",
                ),
            ]
        )
        session.commit()

        result = highest_risk_response(session)
        assert result["count"] == 3
        assert result["servers"][0]["p_critical"] == 0.9
        assert all(server["server_id"] != "srv-distractor" for server in result["servers"])

    print("PASS")