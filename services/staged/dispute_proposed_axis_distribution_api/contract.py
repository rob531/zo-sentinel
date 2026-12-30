from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.types import JSON

    from app.db import get_session
    from app.models import Base, McpScoreDispute

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    axes_column = McpScoreDispute.__table__.c.proposed_axes

    def axes_value(value):
        if isinstance(axes_column.type, JSON):
            return value
        return json.dumps(value)

    now = datetime.utcnow()
    rows = [
        {
            "server_id": "srv-1",
            "proposed_overall_risk": 8.0,
            "proposed_axes": {"security": 8},
            "explanation": "Increase the security axis.",
            "reason_category": "model_drift",
            "status": "open",
            "submitted_by": "analyst-1",
            "created_at": now - timedelta(days=1),
        },
        {
            "server_id": "srv-1",
            "proposed_overall_risk": 6.0,
            "proposed_axes": {"security": 5, "privacy": 3},
            "explanation": "Adjust security and privacy.",
            "reason_category": "model_drift",
            "status": "resolved",
            "submitted_by": "analyst-1",
            "created_at": now - timedelta(days=2),
        },
        {
            "server_id": "srv-2",
            "proposed_overall_risk": 4.0,
            "proposed_axes": {"privacy": 2},
            "explanation": "Reduce privacy risk.",
            "reason_category": "new_evidence",
            "status": "open",
            "submitted_by": "analyst-2",
            "created_at": now - timedelta(days=3),
        },
        {
            "server_id": "srv-2",
            "proposed_overall_risk": 5.0,
            "proposed_axes": {"availability": 4, "security": 1},
            "explanation": "Correct availability and security.",
            "reason_category": "new_evidence",
            "status": "resolved",
            "submitted_by": "analyst-2",
            "created_at": now - timedelta(days=4),
        },
        {
            "server_id": "srv-3",
            "proposed_overall_risk": 7.0,
            "proposed_axes": ["security", "performance"],
            "explanation": "Increase security and performance.",
            "reason_category": "policy_change",
            "status": "open",
            "submitted_by": "analyst-3",
            "created_at": now - timedelta(days=5),
        },
        {
            "server_id": "srv-3",
            "proposed_overall_risk": 3.0,
            "proposed_axes": {"performance": 6, "privacy": 1},
            "explanation": "Reduce performance and privacy risk.",
            "reason_category": "policy_change",
            "status": "resolved",
            "submitted_by": "analyst-3",
            "created_at": now - timedelta(days=6),
        },
    ]

    session = TestingSession()
    try:
        for row in rows:
            row = dict(row)
            row["proposed_axes"] = axes_value(row["proposed_axes"])
            session.add(McpScoreDispute(**row))
        session.commit()
    finally:
        session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get(
        "/api/disputes/proposed-axis-distribution",
        params={"days": 30},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["days"] == 30, body
    assert body["total"] == 6, body

    axis_counts = {item["axis_name"]: item["proposals"] for item in body["by_axis"]}
    assert axis_counts == {
        "security": 4,
        "privacy": 3,
        "availability": 1,
        "performance": 2,
    }, body

    assert sum(item["count"] for item in body["by_reason_category"]) == 6, body
    assert body["generated_at"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)