"""logic.py -- the service's data/computation layer (one concern, one file).

The service reads the authoritative application database through the real
SQLAlchemy session and model definitions.
"""
from __future__ import annotations

from typing import Any, Dict, List

from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient
from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def _scored_at_string(value: Any) -> str | None:
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def get_axis_decision_rule_coverage(db: Session) -> Dict[str, Any]:
    """Return decision-rule coverage statistics grouped by axis name."""
    rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            func.count(McpLlmAxisScore.id),
            func.count(distinct(McpLlmAxisScore.decision_rule_version)),
            func.count(distinct(McpLlmAxisScore.model_version)),
            func.sum(
                case(
                    (McpLlmAxisScore.escalated.is_(True), 1),
                    else_=0,
                )
            ),
            func.sum(
                case(
                    (McpLlmAxisScore.label_index.is_(None), 1),
                    else_=0,
                )
            ),
            func.max(McpLlmAxisScore.scored_at),
        )
        .group_by(McpLlmAxisScore.axis_name)
        .order_by(McpLlmAxisScore.axis_name)
    ).all()

    by_axis: List[Dict[str, Any]] = []
    for axis_name, row_count, rule_versions, model_versions, escalated, missing_label_index, latest_scored_at in rows:
        by_axis.append(
            {
                "axis_name": str(axis_name),
                "rows": int(row_count or 0),
                "rule_versions": int(rule_versions or 0),
                "model_versions": int(model_versions or 0),
                "escalated": int(escalated or 0),
                "missing_label_index": int(missing_label_index or 0),
                "latest_scored_at": _scored_at_string(latest_scored_at),
            }
        )

    return {
        "total_rows": sum(axis["rows"] for axis in by_axis),
        "by_axis": by_axis,
    }


def axis_decision_rule_coverage(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service router."""
    return get_axis_decision_rule_coverage(db)


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with TestingSession() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="server-a",
                    axis_name="safety",
                    label="ok",
                    label_index=0,
                    p_top=0.1,
                    p_critical=0.0,
                    p_danger=0.2,
                    escalated=True,
                    escalated_to="review",
                    decision_rule_version="rule-v1",
                    model_version="model-v1",
                    adapter_sha256="sha-a",
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="server-b",
                    axis_name="safety",
                    label="unknown",
                    label_index=None,
                    p_top=0.3,
                    p_critical=0.1,
                    p_danger=0.2,
                    escalated=False,
                    escalated_to=None,
                    decision_rule_version="rule-v2",
                    model_version="model-v2",
                    adapter_sha256="sha-b",
                ),
                McpLlmAxisScore(
                    id=3,
                    server_id="server-c",
                    axis_name="privacy",
                    label="ok",
                    label_index=1,
                    p_top=0.2,
                    p_critical=0.0,
                    p_danger=0.1,
                    escalated=False,
                    escalated_to=None,
                    decision_rule_version="rule-v1",
                    model_version="model-v1",
                    adapter_sha256="sha-c",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/axis/decision-rule-coverage")
    def coverage(session: Session = Depends(get_session)):
        return get_axis_decision_rule_coverage(session)

    test_app.dependency_overrides[get_session] = lambda: TestingSession()
    response = TestClient(test_app).get("/api/axis/decision-rule-coverage")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3
    safety = next(axis for axis in payload["by_axis"] if axis["rows"] == 2)
    assert safety["escalated"] == 1
    assert safety["missing_label_index"] == 1
    assert safety["rule_versions"] == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()