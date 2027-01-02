"""Data and computation layer for the axis score rule-version mix API."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpLlmAxisScore


VALID_AXIS_NAMES = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)


def axis_score_rule_version_mix(db: Session) -> Dict[str, Any]:
    """Compute the rule-version and model-version mix for valid axis scores."""
    valid_axis = McpLlmAxisScore.axis_name.in_(VALID_AXIS_NAMES)
    present_rule_version = and_(
        McpLlmAxisScore.decision_rule_version.is_not(None),
        func.trim(McpLlmAxisScore.decision_rule_version) != "",
    )

    total_rows = int(
        db.execute(
            select(func.count())
            .select_from(McpLlmAxisScore)
            .where(valid_axis)
        ).scalar_one()
    )

    rule_rows = db.execute(
        select(
            McpLlmAxisScore.decision_rule_version,
            func.count(),
            func.count(func.distinct(McpLlmAxisScore.server_id)),
        )
        .where(valid_axis, present_rule_version)
        .group_by(McpLlmAxisScore.decision_rule_version)
        .order_by(McpLlmAxisScore.decision_rule_version.asc())
    ).all()
    rule_versions = [
        {"version": version, "rows": int(rows), "servers": int(servers)}
        for version, rows, servers in rule_rows
    ]

    model_rows = db.execute(
        select(McpLlmAxisScore.model_version, func.count())
        .where(valid_axis)
        .group_by(McpLlmAxisScore.model_version)
        .order_by(McpLlmAxisScore.model_version.asc())
    ).all()
    model_versions = [
        {"version": version, "rows": int(rows)} for version, rows in model_rows
    ]

    escalated_rows = int(
        db.execute(
            select(func.count())
            .select_from(McpLlmAxisScore)
            .where(valid_axis, McpLlmAxisScore.escalated.is_(True))
        ).scalar_one()
    )

    target_rows = db.execute(
        select(McpLlmAxisScore.escalated_to, func.count())
        .where(
            valid_axis,
            McpLlmAxisScore.escalated.is_(True),
            McpLlmAxisScore.escalated_to.is_not(None),
            func.trim(McpLlmAxisScore.escalated_to) != "",
        )
        .group_by(McpLlmAxisScore.escalated_to)
        .order_by(func.count().desc(), McpLlmAxisScore.escalated_to.asc())
    ).all()
    top_targets = [
        {"label": label, "count": int(count)} for label, count in target_rows
    ]

    missing_rule_version_rows = int(
        db.execute(
            select(func.count())
            .select_from(McpLlmAxisScore)
            .where(
                valid_axis,
                or_(
                    McpLlmAxisScore.decision_rule_version.is_(None),
                    func.trim(McpLlmAxisScore.decision_rule_version) == "",
                ),
            )
        ).scalar_one()
    )

    return {
        "total": total_rows,
        "rule_versions": rule_versions,
        "model_versions": model_versions,
        "escalation": {
            "escalated_rows": escalated_rows,
            "rate": escalated_rows / total_rows if total_rows else 0.0,
            "top_targets": top_targets,
        },
        "missing_rule_version_rows": missing_rule_version_rows,
    }


def get_axis_score_rule_version_mix(db: Session) -> Dict[str, Any]:
    return axis_score_rule_version_mix(db)


def get_rule_version_mix(db: Session) -> Dict[str, Any]:
    return axis_score_rule_version_mix(db)


def rule_version_mix(db: Session) -> Dict[str, Any]:
    return axis_score_rule_version_mix(db)


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = session_factory()

    db.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id=1,
                axis_name="overall_risk",
                decision_rule_version="rule-v1",
                model_version="model-a",
                escalated=False,
            ),
            McpLlmAxisScore(
                id=2,
                server_id=2,
                axis_name="auth_strength",
                decision_rule_version="rule-v1",
                model_version="model-b",
                escalated=True,
                escalated_to="security-review",
            ),
            McpLlmAxisScore(
                id=3,
                server_id=1,
                axis_name="capability_breadth",
                decision_rule_version="rule-v1",
                model_version="model-b",
                escalated=False,
            ),
            McpLlmAxisScore(
                id=4,
                server_id=1,
                axis_name="data_sensitivity",
                decision_rule_version="rule-v2",
                model_version="model-a",
                escalated=False,
            ),
            McpLlmAxisScore(
                id=5,
                server_id=2,
                axis_name="network_egress",
                decision_rule_version="rule-v2",
                model_version="model-b",
                escalated=False,
            ),
            McpLlmAxisScore(
                id=6,
                server_id=1,
                axis_name="maintainer_trust",
                decision_rule_version=None,
                model_version="model-a",
                escalated=False,
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/axis-scores/rule-version-mix")
    def read_mix(db: Session = Depends(get_session)):
        return axis_score_rule_version_mix(db)

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/axis-scores/rule-version-mix")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total"] == 6
        assert len(payload["rule_versions"]) == 2
        assert len(payload["model_versions"]) == 2
        assert payload["escalation"]["escalated_rows"] == 1
        assert payload["missing_rule_version_rows"] == 1
        assert payload["escalation"]["top_targets"] == [
            {"label": "security-review", "count": 1}
        ]

    db.close()
    engine.dispose()


if __name__ == "__main__":
    _self_test()
    print("PASS")