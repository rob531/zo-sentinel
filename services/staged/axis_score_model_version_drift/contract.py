"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
seeds required data, calls the endpoint and validates the response.
"""

from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer
    from app.db import get_session
    from app.models import Base, McpLlmAxisScore

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite engine and create tables
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the database with deterministic rows
    sess = TestingSession()
    now = datetime.utcnow()
    sess.add_all(
        [
            McpLlmAxisScore(
                id=1,
                adapter_sha256="a1",
                axis_name="axisA",
                decision_rule_version="dr1",
                escalated=False,
                escalated_to=None,
                label=None,
                label_index=None,
                model_version="v1",
                p_critical=None,
                p_danger=None,
                p_top=None,
                probs=None,
                scored_at=now,
                server_id="srv1",
            ),
            McpLlmAxisScore(
                id=2,
                adapter_sha256="a2",
                axis_name="axisB",
                decision_rule_version="dr1",
                escalated=False,
                escalated_to=None,
                label=None,
                label_index=None,
                model_version="v1",
                p_critical=None,
                p_danger=None,
                p_top=None,
                probs=None,
                scored_at=now,
                server_id="srv2",
            ),
            McpLlmAxisScore(
                id=3,
                adapter_sha256="a3",
                axis_name="axisA",
                decision_rule_version="dr2",
                escalated=True,
                escalated_to=None,
                label=None,
                label_index=None,
                model_version="v2",
                p_critical=None,
                p_danger=None,
                p_top=None,
                probs=None,
                scored_at=now,
                server_id="srv1",
            ),
            McpLlmAxisScore(
                id=4,
                adapter_sha256="a4",
                axis_name="axisB",
                decision_rule_version="dr2",
                escalated=False,
                escalated_to=None,
                label=None,
                label_index=None,
                model_version="v2",
                p_critical=None,
                p_danger=None,
                p_top=None,
                probs=None,
                scored_at=now,
                server_id="srv3",
            ),
        ]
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

    # Build FastAPI app with the router and override the DB dependency
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Exercise the endpoint
    client = TestClient(app)
    response = client.get("/api/axis/model-version-drift")
    assert response.status_code == 200, response.text
    body = response.json()

    # Top‑level aggregates
    assert body["total_groups"] == 2, body
    assert body["total_rows"] == 4, body

    # Find the group for model_version "v2"
    v2_group = next(
        (g for g in body["groups"] if g["model_version"] == "v2"), None
    )
    assert v2_group is not None, body

    # Validate counts for the "v2" group
    assert v2_group["rows"] == 2, v2_group
    assert v2_group["servers"] == 2, v2_group
    assert len(v2_group["axes"]) == 2, v2_group
    assert v2_group["escalated"] == 1, v2_group

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)