"""Acceptance self-test for the axis escalation rate report service."""

from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpLlmAxisScore, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv3", name="C", risk_tier="LOW"))

    session.add(
        McpLlmAxisScore(
            id=1,
            axis_name="safety",
            model_version="v1",
            server_id="srv1",
            escalated=True,
            escalated_to="tier2",
        )
    )
    session.add(
        McpLlmAxisScore(
            id=2,
            axis_name="safety",
            model_version="v1",
            server_id="srv2",
            escalated=True,
            escalated_to="tier2",
        )
    )
    session.add(
        McpLlmAxisScore(
            id=3,
            axis_name="safety",
            model_version="v1",
            server_id="srv3",
            escalated=False,
        )
    )
    session.add(
        McpLlmAxisScore(
            id=4,
            axis_name="security",
            model_version="v1",
            server_id="srv1",
            escalated=False,
        )
    )
    session.add(
        McpLlmAxisScore(
            id=5,
            axis_name="security",
            model_version="v1",
            server_id="srv2",
            escalated=False,
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/axis/escalation-rate")
    assert response.status_code == 200, response.text

    body = response.json()
    axes = body["axes"]
    axis_names = {axis["axis_name"] for axis in axes}
    assert "safety" in axis_names, body
    assert "security" in axis_names, body

    safety = next(axis for axis in axes if axis["axis_name"] == "safety")
    assert safety["scored"] == 3, body
    assert safety["escalated"] == 2, body
    assert safety["escalation_rate"] == safety["escalated"] / safety["scored"], body
    assert safety["escalated_to"] == {"tier2": 2}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)