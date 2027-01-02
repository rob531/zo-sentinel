"""Logic for the escalated-to axis score API."""
from __future__ import annotations

import uuid
from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


router = APIRouter(prefix="/api")


def escalated_to_distribution(db: Session) -> Dict[str, Any]:
    """Return escalation target and axis distributions for escalated scores."""
    target_rows = db.execute(
        select(
            McpLlmAxisScore.escalated_to,
            func.count(McpLlmAxisScore.id),
        )
        .where(
            McpLlmAxisScore.escalated.is_(True),
            McpLlmAxisScore.escalated_to.is_not(None),
        )
        .group_by(McpLlmAxisScore.escalated_to)
        .order_by(McpLlmAxisScore.escalated_to)
    ).all()

    axis_rows = db.execute(
        select(
            McpLlmAxisScore.axis_name,
            func.count(McpLlmAxisScore.id),
        )
        .where(McpLlmAxisScore.escalated.is_(True))
        .group_by(McpLlmAxisScore.axis_name)
        .order_by(McpLlmAxisScore.axis_name)
    ).all()

    unlabelled_row = db.execute(
        select(func.count(McpLlmAxisScore.id)).where(
            McpLlmAxisScore.escalated.is_(True),
            McpLlmAxisScore.escalated_to.is_(None),
        )
    ).scalar_one()

    by_target: List[Dict[str, Any]] = [
        {"escalated_to": target, "count": int(count)}
        for target, count in target_rows
    ]
    by_axis: List[Dict[str, Any]] = [
        {"axis_name": axis_name, "count": int(count)}
        for axis_name, count in axis_rows
    ]

    return {
        "escalated_total": sum(item["count"] for item in by_target)
        + int(unlabelled_row),
        "by_target": by_target,
        "by_axis": by_axis,
        "unlabelled_count": int(unlabelled_row),
    }


@router.get("/axis-scores/escalated-to")
def get_escalated_to_scores(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return escalated_to_distribution(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session as SqlAlchemySession
    from sqlalchemy.pool import StaticPool

    def test_value(column: Any, index: int) -> Any:
        try:
            python_type = column.type.python_type
        except (AttributeError, NotImplementedError):
            python_type = str

        if python_type is int:
            return index
        if python_type is uuid.UUID:
            return uuid.uuid4()
        return f"{column.name}-test-{index}"

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(bind=engine)

    def override_get_session():
        with SqlAlchemySession(engine) as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    columns = McpLlmAxisScore.__table__.columns
    with SqlAlchemySession(engine) as session:
        rows = [
            McpLlmAxisScore(
                id=test_value(columns["id"], 1),
                adapter_sha256="a" * 64,
                axis_name="security",
                escalated=True,
                escalated_to="HIGH_RISK_ISOLATED",
                model_version="test-model",
                p_top=0.95,
                server_id=test_value(columns["server_id"], 1),
            ),
            McpLlmAxisScore(
                id=test_value(columns["id"], 2),
                adapter_sha256="b" * 64,
                axis_name="reliability",
                escalated=True,
                escalated_to="CAUTION_LIMITED",
                model_version="test-model",
                p_top=0.85,
                server_id=test_value(columns["server_id"], 2),
            ),
            McpLlmAxisScore(
                id=test_value(columns["id"], 3),
                adapter_sha256="c" * 64,
                axis_name="security",
                escalated=True,
                escalated_to=None,
                model_version="test-model",
                p_top=0.75,
                server_id=test_value(columns["server_id"], 3),
            ),
        ]
        session.add_all(rows)
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/axis-scores/escalated-to")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["escalated_total"] == 3
        assert payload["unlabelled_count"] == 1
        assert payload["by_target"] == [
            {"escalated_to": "CAUTION_LIMITED", "count": 1},
            {"escalated_to": "HIGH_RISK_ISOLATED", "count": 1},
        ]
        assert payload["by_axis"] == [
            {"axis_name": "reliability", "count": 1},
            {"axis_name": "security", "count": 2},
        ]

    print("PASS")