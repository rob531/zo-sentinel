"""Axis model-version profile computation over the application database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


def _version_label(value: str | None) -> str:
    return value or "unknown"


def axis_model_version_profile(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return model- and decision-rule-version activity for recent axis scores."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    score = McpLlmAxisScore

    total_rows = int(
        db.execute(
            select(func.count())
            .select_from(score)
            .where(score.scored_at >= cutoff)
        ).scalar_one()
    )

    model_rows = db.execute(
        select(
            score.model_version,
            score.decision_rule_version,
            func.count().label("row_count"),
            func.count(func.distinct(score.server_id)).label("server_count"),
        )
        .where(score.scored_at >= cutoff)
        .group_by(score.model_version, score.decision_rule_version)
        .order_by(score.model_version, score.decision_rule_version)
    ).all()

    axis_rows = db.execute(
        select(
            score.model_version,
            score.axis_name,
            func.count().label("axis_rows"),
        )
        .where(score.scored_at >= cutoff)
        .group_by(score.model_version, score.axis_name)
    ).all()

    top_axes: Dict[str, tuple[str, int]] = {}
    for model_version, axis_name, axis_count in axis_rows:
        model_key = _version_label(model_version)
        axis_key = _version_label(axis_name)
        count = int(axis_count)
        current = top_axes.get(model_key)
        if current is None or count > current[1] or (
            count == current[1] and axis_key < current[0]
        ):
            top_axes[model_key] = (axis_key, count)

    model_versions = []
    for model_version, decision_rule_version, row_count, server_count in model_rows:
        model_key = _version_label(model_version)
        top_axis, top_axis_rows = top_axes.get(model_key, ("unknown", 0))
        model_versions.append(
            {
                "model_version": model_key,
                "decision_rule_version": _version_label(decision_rule_version),
                "row_count": int(row_count),
                "server_count": int(server_count),
                "top_axis": top_axis,
                "top_axis_rows": top_axis_rows,
            }
        )

    decision_rows = db.execute(
        select(
            score.decision_rule_version,
            func.count().label("row_count"),
        )
        .where(score.scored_at >= cutoff)
        .group_by(score.decision_rule_version)
        .order_by(score.decision_rule_version)
    ).all()

    decision_rule_versions = [
        {
            "decision_rule_version": _version_label(decision_rule_version),
            "row_count": int(row_count),
        }
        for decision_rule_version, row_count in decision_rows
    ]

    return {
        "days": days,
        "total_rows": total_rows,
        "model_versions": model_versions,
        "decision_rule_versions": decision_rule_versions,
    }


get_axis_model_versions = axis_model_version_profile
get_axis_model_version_profile = axis_model_version_profile
get_model_version_profile = axis_model_version_profile


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/axis/model-versions")
    def axis_model_versions_endpoint(
        days: int = 30,
        db: Session = Depends(get_session),
    ):
        return axis_model_version_profile(db, days)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    seeded = [
        (1, "server-1", "alpha", "rule-1", "model-1"),
        (2, "server-2", "beta", "rule-1", "model-1"),
        (3, "server-3", "beta", "rule-2", "model-1"),
        (4, "server-1", "gamma", "rule-1", "model-2"),
        (5, "server-2", "gamma", "rule-2", "model-2"),
        (6, "server-3", "alpha", "rule-2", "model-2"),
    ]

    with TestSession() as session:
        for index, server_id, axis_name, rule_version, model_version in seeded:
            session.add(
                McpLlmAxisScore(
                    id=index,
                    server_id=server_id,
                    axis_name=axis_name,
                    label=axis_name,
                    label_index=index,
                    probs={},
                    p_top=0.5,
                    p_critical=0.1,
                    p_danger=0.2,
                    escalated=False,
                    escalated_to=None,
                    decision_rule_version=rule_version,
                    model_version=model_version,
                    adapter_sha256="test-adapter",
                    scored_at=now,
                )
            )
        session.commit()

    response = TestClient(test_app).get(
        "/api/axis/model-versions", params={"days": 30}
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["days"] == 30
    assert payload["total_rows"] == len(seeded)
    assert sum(item["row_count"] for item in payload["model_versions"]) == len(seeded)
    assert len({item["model_version"] for item in payload["model_versions"]}) >= 2
    assert len(payload["decision_rule_versions"]) == 2
    print("PASS")