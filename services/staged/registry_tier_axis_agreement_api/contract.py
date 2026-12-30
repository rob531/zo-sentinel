"""Acceptance self-test for the registry tier-axis agreement service."""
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv3", name="C", risk_tier="LOW"))
    session.add(
        McpLlmAxisScore(
            id=1,
            server_id="srv1",
            axis_name="overall_risk",
            label="HIGH",
            model_version="test",
            p_top=0.9,
        )
    )
    session.add(
        McpLlmAxisScore(
            id=2,
            server_id="srv2",
            axis_name="overall_risk",
            label="HIGH",
            model_version="test",
            p_top=0.8,
        )
    )
    session.add(
        McpLlmAxisScore(
            id=3,
            server_id="srv3",
            axis_name="overall_risk",
            label="HIGH",
            model_version="test",
            p_top=0.7,
        )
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
    response = client.get("/api/registry/tier-axis-agreement")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["servers_scored"] == 3, body
    assert body["agreement"] == 2, body
    assert body["disagreement"] == 1, body
    assert 0.6 <= body["agreement_rate"] <= 0.7, body
    assert body["crosstab"] == {"HIGH": {"HIGH": 2}, "LOW": {"HIGH": 1}}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)