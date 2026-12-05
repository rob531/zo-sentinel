"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
overrides the real DB dependency, seeds test data, calls the endpoint and
asserts the expected response.  Prints ``PASS`` on success, otherwise exits
with a non‑zero status.
"""
from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # In‑memory SQLite engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer (will be overridden for the test)
    from app.db import get_session
    from app.models import Base, McpLlmAxisScore

    # Router that implements the service
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite DB that mirrors the real schema
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the required rows
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    common_kwargs = {
        "adapter_sha256": "a" * 64,
        "decision_rule_version": "v1",
        "escalated": False,
        "escalated_to": None,
        "model_version": "m1",
        "probs": "{}",
        "p_top": 0.5,
        "p_critical": 0.1,
        "p_danger": 0.2,
        "scored_at": datetime.utcnow(),
    }

    rows = [
        # overall_risk – two different labels
        McpLlmAxisScore(
            id=1,
            server_id="srv1",
            axis_name="overall_risk",
            label="LOW",
            label_index=0,
            **common_kwargs,
        ),
        McpLlmAxisScore(
            id=2,
            server_id="srv2",
            axis_name="overall_risk",
            label="HIGH",
            label_index=1,
            **common_kwargs,
        ),
        # auth_strength – consistent label but one out‑of‑range index
        McpLlmAxisScore(
            id=3,
            server_id="srv1",
            axis_name="auth_strength",
            label="MEDIUM",
            label_index=2,
            **common_kwargs,
        ),
        McpLlmAxisScore(
            id=4,
            server_id="srv2",
            axis_name="auth_strength",
            label="MEDIUM",
            label_index=2,
            **common_kwargs,
        ),
        McpLlmAxisScore(
            id=5,
            server_id="srv3",
            axis_name="auth_strength",
            label="MEDIUM",
            label_index=9,  # out of the 0‑6 range
            **common_kwargs,
        ),
    ]

    sess.add_all(rows)
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override that yields a fresh session per request
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app, mount router, inject override
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute the request and validate the contract
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/axes/label-consistency")
    assert response.status_code == 200, response.text
    body = response.json()

    # total rows
    assert body["total_rows"] == 5, body

    # locate the two axes in the payload
    axes_by_name = {ax["axis_name"]: ax for ax in body["axes"]}

    # overall_risk – should have two distinct labels and be flagged inconsistent
    overall = axes_by_name.get("overall_risk")
    assert overall is not None, body
    assert overall["distinct_labels"] == 2, overall
    assert "overall_risk" in body["inconsistent_axes"], body

    # auth_strength – should report one out‑of‑range row
    auth = axes_by_name.get("auth_strength")
    assert auth is not None, body
    assert auth["out_of_range_rows"] == 1, auth

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)