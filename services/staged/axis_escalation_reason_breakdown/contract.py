"""Acceptance self-test for the axis escalation reason breakdown service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="srv-auth-1",
                axis_name="auth_strength",
                label="high",
                label_index=0,
                probs={"high": 0.9},
                p_top=0.9,
                p_critical=0.8,
                p_danger=0.7,
                escalated=True,
                escalated_to="HIGH",
                decision_rule_version="v1",
                model_version="test-model",
                adapter_sha256="test-sha",
            ),
            McpLlmAxisScore(
                id=2,
                server_id="srv-auth-2",
                axis_name="auth_strength",
                label="high",
                label_index=0,
                probs={"high": 0.85},
                p_top=0.85,
                p_critical=0.75,
                p_danger=0.65,
                escalated=True,
                escalated_to="HIGH",
                decision_rule_version="v1",
                model_version="test-model",
                adapter_sha256="test-sha",
            ),
            McpLlmAxisScore(
                id=3,
                server_id="srv-exploit-1",
                axis_name="exploit_surface",
                label="low",
                label_index=0,
                probs={"low": 0.8},
                p_top=0.8,
                p_critical=0.1,
                p_danger=0.2,
                escalated=False,
                escalated_to=None,
                decision_rule_version="v1",
                model_version="test-model",
                adapter_sha256="test-sha",
            ),
            McpLlmAxisScore(
                id=4,
                server_id="srv-other-1",
                axis_name="bogus_axis",
                label="high",
                label_index=0,
                probs={"high": 0.95},
                p_top=0.95,
                p_critical=0.9,
                p_danger=0.8,
                escalated=True,
                escalated_to="HIGH",
                decision_rule_version="v1",
                model_version="test-model",
                adapter_sha256="test-sha",
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/axis-scores/escalation-reason-breakdown")
    assert response.status_code == 200, response.text

    body = response.json()
    escalated = body["escalated"]
    by_axis = escalated["by_axis"]

    auth = next(item for item in by_axis if item["axis_name"] == "auth_strength")
    assert auth["count"] == 2, body

    other = next(item for item in by_axis if item["axis_name"] == "OTHER")
    assert other["count"] == 1, body

    all_axes = {item["axis_name"]: item for item in body["by_axis_all"]}
    assert isinstance(all_axes["auth_strength"]["escalation_rate"], float), body
    assert all_axes["auth_strength"]["escalation_rate"] == 1.0, body
    assert all_axes["exploit_surface"]["escalation_rate"] == 0.0, body
    assert "OTHER" in all_axes, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)