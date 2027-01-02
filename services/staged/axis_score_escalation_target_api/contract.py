"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite database.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script prints ``PASS`` and exits 0. Any exception causes ``FAIL`` and a
non‑zero exit.
"""
from __future__ import annotations

import sys

def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, McpLlmAxisScore

    from .router import router

    # ------------------------------------------------------------------ #
    # In‑memory SQLite engine and session factory
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed minimal data: three servers and one escalated axis score
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    sess.add_all(
        [
            McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"),
            McpServerRegistry(server_id="srv3", name="C", risk_tier="LOW"),
        ]
    )
    sess.add(
        McpLlmAxisScore(
            id=1,
            server_id="srv1",
            axis_name="auth_strength",
            label="some_label",
            label_index=1,
            probs="{}",
            p_top=0.8,
            p_critical=0.0,
            p_danger=0.0,
            escalated=True,
            escalated_to="overall_risk",
            decision_rule_version="v1",
            model_version="v1",
            adapter_sha256="deadbeef",
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override to use the in‑memory session
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app with router and overrides
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute test request
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/scores/escalation-targets")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_escalated_servers"] == 1, body
    esc = body["escalations"][0]
    assert esc["axis_name"] == "auth_strength", body
    assert esc["escalated_to"] == "overall_risk", body
    assert abs(esc["avg_p_top"] - 0.8) < 1e-6, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)