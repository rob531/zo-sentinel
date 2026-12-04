"""logic.py -- model-version cohort aggregation over the real application data."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def get_model_version_cohorts(db: Session) -> List[Dict[str, Any]]:
    """Return score statistics grouped by decision-rule and model version."""
    rows = db.execute(
        select(
            McpLlmAxisScore.decision_rule_version,
            McpLlmAxisScore.model_version,
            func.count(McpLlmAxisScore.id).label("rows"),
            func.count(func.distinct(McpLlmAxisScore.server_id)).label("servers"),
            func.avg(McpLlmAxisScore.p_top).label("mean_p_top"),
            func.avg(McpLlmAxisScore.p_critical).label("mean_p_critical"),
            func.sum(
                func.cast(McpLlmAxisScore.escalated, __import__("sqlalchemy").Integer)
            ).label("escalated"),
            func.min(McpLlmAxisScore.scored_at).label("first_scored_at"),
            func.max(McpLlmAxisScore.scored_at).label("last_scored_at"),
        )
        .group_by(
            McpLlmAxisScore.decision_rule_version,
            McpLlmAxisScore.model_version,
        )
        .order_by(
            McpLlmAxisScore.decision_rule_version,
            McpLlmAxisScore.model_version,
        )
    ).all()

    cohorts: List[Dict[str, Any]] = []
    for row in rows:
        cohorts.append(
            {
                "decision_rule_version": row.decision_rule_version,
                "model_version": row.model_version,
                "rows": int(row.rows or 0),
                "servers": int(row.servers or 0),
                "mean_p_top": float(row.mean_p_top or 0.0),
                "mean_p_critical": float(row.mean_p_critical or 0.0),
                "escalated": int(row.escalated or 0),
                "first_scored_at": row.first_scored_at,
                "last_scored_at": row.last_scored_at,
            }
        )
    return cohorts


if __name__ == "__main__":
    from datetime import timezone

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from starlette.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    db = session_factory()
    now = datetime.now(timezone.utc)
    samples = [
        ("rule-v1", "model-v1", "server-a", 0.2, 0.8, False, 1),
        ("rule-v1", "model-v1", "server-b", 0.4, 0.6, True, 2),
        ("rule-v1", "model-v2", "server-c", 0.6, 0.4, False, 3),
        ("rule-v2", "model-v1", "server-d", 0.8, 0.2, True, 4),
        ("rule-v2", "model-v2", "server-e", 1.0, 0.0, False, 5),
        ("rule-v2", "model-v2", "server-f", 0.0, 1.0, True, 6),
    ]
    for index, (
        rule_version,
        model_version,
        server_id,
        p_top,
        p_critical,
        escalated,
        row_id,
    ) in enumerate(samples):
        db.add(
            McpLlmAxisScore(
                id=row_id,
                server_id=server_id,
                axis_name="security",
                label="label",
                label_index=index,
                probs={},
                p_top=p_top,
                p_critical=p_critical,
                p_danger=0.0,
                escalated=escalated,
                escalated_to=None,
                decision_rule_version=rule_version,
                model_version=model_version,
                adapter_sha256="adapter",
                scored_at=now,
            )
        )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()

    @that_app.get("/api/axis/model-version-cohort")
    def model_version_cohort(session: Session = Depends(get_session)):
        return {"cohorts": get_model_version_cohorts(session)}

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/axis/model-version-cohort")
    assert response.status_code == 200
    cohorts = response.json()["cohorts"]
    assert len(cohorts) == 4
    cohort = next(
        item
        for item in cohorts
        if item["decision_rule_version"] == "rule-v1"
        and item["model_version"] == "model-v1"
    )
    assert abs(cohort["mean_p_top"] - 0.3) < 1e-9
    assert all(0.0 <= item["mean_p_top"] <= 1.0 for item in cohorts)
    print("PASS")
    db.close()
    engine.dispose()