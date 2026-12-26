"""contract.py -- acceptance self‑test for axis_escalation_target_distribution_api.

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
seeds a few McpLlmAxisScore rows, calls the endpoint and validates the
response shape and aggregated values.

Exit code 0 prints “PASS”, any exception prints “FAIL” and exits 1.
"""
from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLite in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer
    from app.db import get_session
    from app.models import Base, McpLlmAxisScore

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite DB that mirrors the real schema
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed data
    sess = TestingSession()
    # two escalated rows with the same target, different servers/axes
    sess.add(
        McpLlmAxisScore(
            id=1,
            server_id="srvA",
            axis_name="axis1",
            label="low",
            label_index=0,
            probs="[0.7,0.3]",
            p_top=0.7,
            p_critical=0.1,
            p_danger=0.2,
            escalated=True,
            escalated_to="teamA",
            decision_rule_version="v1",
            model_version="m1",
            adapter_sha256="a"*64,
            scored_at=datetime.utcnow(),
        )
    )
    sess.add(
        McpLlmAxisScore(
            id=2,
            server_id="srvB",
            axis_name="axis2",
            label="high",
            label_index=1,
            probs="[0.2,0.8]",
            p_top=0.8,
            p_critical=0.3,
            p_danger=0.5,
            escalated=True,
            escalated_to="teamA",
            decision_rule_version="v1",
            model_version="m1",
            adapter_sha256="b"*64,
            scored_at=datetime.utcnow(),
        )
    )
    # escalated row with NULL escalated_to
    sess.add(
        McpLlmAxisScore(
            id=3,
            server_id="srvC",
            axis_name="axis3",
            label="medium",
            label_index=2,
            probs="[0.4,0.6]",
            p_top=0.6,
            p_critical=0.2,
            p_danger=0.4,
            escalated=True,
            escalated_to=None,
            decision_rule_version="v1",
            model_version="m1",
            adapter_sha256="c"*64,
            scored_at=datetime.utcnow(),
        )
    )
    # a non‑escalated row (should be ignored)
    sess.add(
        McpLlmAxisScore(
            id=4,
            server_id="srvD",
            axis_name="axis4",
            label="low",
            label_index=0,
            probs="[0.9,0.1]",
            p_top=0.9,
            p_critical=0.05,
            p_danger=0.05,
            escalated=False,
            escalated_to=None,
            decision_rule_version="v1",
            model_version="m1",
            adapter_sha256="d"*64,
            scored_at=datetime.utcnow(),
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override that yields a fresh session per request
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # Build FastAPI app with router and override
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute test request
    client = TestClient(app)
    response = client.get("/api/axis/scores/escalation-target-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    # Validate aggregation
    assert body["total_escalations"] == 3, body
    assert body["escalated_rows"] == 3, body

    targets = {t["escalated_to"]: t for t in body.get("targets", [])}
    assert len(targets) == 2, body

    team_a = targets.get("teamA")
    assert team_a is not None, body
    assert team_a["count"] == 2, body
    assert team_a["distinct_servers"] == 2, body

    unspecified = targets.get("unspecified")
    assert unspecified is not None, body
    assert unspecified["count"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)