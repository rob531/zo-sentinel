"""Acceptance self-test for axis_pcritical_top_axis_api."""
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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv3", name="C", risk_tier="LOW"))
    session.add_all(
        [
            McpLlmAxisScore(
                id=1,
                server_id="srv1",
                axis_name="overall_risk",
                model_version="test-model",
                p_top=0.80,
                p_critical=0.90,
                p_danger=0.10,
                escalated=True,
            ),
            McpLlmAxisScore(
                id=2,
                server_id="srv2",
                axis_name="auth_strength",
                model_version="test-model",
                p_top=0.60,
                p_critical=0.70,
                p_danger=0.20,
                escalated=False,
            ),
            McpLlmAxisScore(
                id=3,
                server_id="srv3",
                axis_name="capability_breadth",
                model_version="test-model",
                p_top=0.50,
                p_critical=0.60,
                p_danger=0.30,
                escalated=False,
            ),
            McpLlmAxisScore(
                id=4,
                server_id="srv1",
                axis_name="data_sensitivity",
                model_version="test-model",
                p_top=0.30,
                p_critical=0.40,
                p_danger=0.10,
                escalated=False,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/axis/p-critical-top-axis")
    assert response.status_code == 200, response.text

    body = response.json()
    axes = body["axes"]
    assert len(axes) == 4, body
    assert {axis["axis_name"] for axis in axes} == {
        "overall_risk",
        "auth_strength",
        "capability_breadth",
        "data_sensitivity",
    }, body

    overall = next(axis for axis in axes if axis["axis_name"] == "overall_risk")
    assert overall["critical_top_count"] == 1, body
    assert body["totals"]["rows"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)