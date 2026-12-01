"""contract.py -- acceptance self‑test for the axis_escalation_rate_by_axis service.

Running this module as a script will start the service with an in‑memory SQLite
database, seed it with deterministic data, invoke the HTTP endpoint and assert
that the response matches the expectations.  A successful run prints ``PASS``
and exits with status 0; any failure prints ``FAIL`` and exits with status 1.
"""

from __future__ import annotations

import sys
from typing import Dict, List

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLite in‑memory engine for hermetic testing
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real application data layer
    from app.db import get_session
    from app.models import Base, McpLlmAxisScore, McpServerRegistry

    # Router that implements the service endpoint
    from .router import router

    # --------------------------------------------------------------------- #
    # Set up an in‑memory SQLite database that mirrors the real schema.
    # --------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # --------------------------------------------------------------------- #
    # Seed deterministic data.
    # --------------------------------------------------------------------- #
    sess = TestingSession()
    # Server registry rows (referenced by scores)
    sess.add(McpServerRegistry(server_id="srv1", name="Server‑One", risk_tier="HIGH"))
    sess.add(McpServerRegistry(server_id="srv2", name="Server‑Two", risk_tier="LOW"))
    # Axis scores – three distinct axes, one of them has an escalated row.
    sess.add(
        McpLlmAxisScore(
            id=1,
            axis_name="overall_risk",
            model_version="m1",
            server_id="srv1",
            decision_rule_version="v1",
            escalated=False,
            escalated_to=None,
            p_top=0.60,
        )
    )
    sess.add(
        McpLlmAxisScore(
            id=2,
            axis_name="overall_risk",
            model_version="m1",
            server_id="srv2",
            decision_rule_version="v1",
            escalated=True,
            escalated_to="critical",
            p_top=0.80,
        )
    )
    sess.add(
        McpLlmAxisScore(
            id=3,
            axis_name="auth_strength",
            model_version="m1",
            server_id="srv1",
            decision_rule_version="v1",
            escalated=False,
            escalated_to=None,
            p_top=0.70,
        )
    )
    sess.add(
        McpLlmAxisScore(
            id=4,
            axis_name="capability_breadth",
            model_version="m1",
            server_id="srv2",
            decision_rule_version="v1",
            escalated=False,
            escalated_to=None,
            p_top=0.50,
        )
    )
    sess.commit()
    sess.close()

    # --------------------------------------------------------------------- #
    # Dependency override so the service uses the in‑memory session.
    # --------------------------------------------------------------------- #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # --------------------------------------------------------------------- #
    # Build the FastAPI app, mount the router, apply the override.
    # --------------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # --------------------------------------------------------------------- #
    # Execute the request against the test client and validate the payload.
    # --------------------------------------------------------------------- #
    client = TestClient(app)
    response = client.get("/api/axis/escalation-rate")
    assert response.status_code == 200, f"Unexpected status: {response.status_code} – {response.text}"
    body: List[Dict] = response.json()

    # Expect exactly the three seeded axis names.
    expected_axes = {"overall_risk", "auth_strength", "capability_breadth"}
    received_axes = {item["axis_name"] for item in body}
    assert received_axes == expected_axes, f"Axes mismatch – expected {expected_axes}, got {received_axes}"

    # Locate the record for the axis that has an escalated row.
    overall = next(item for item in body if item["axis_name"] == "overall_risk")
    # Two rows total, one escalated → rate 0.5 (rounded to 4 dp)
    assert overall["total"] == 2, f"overall_risk total mismatch: {overall['total']}"
    assert overall["escalated"] == 1, f"overall_risk escalated count mismatch: {overall['escalated']}"
    assert abs(overall["escalated_rate"] - 0.5) < 1e-4, f"overall_risk escalated_rate mismatch: {overall['escalated_rate']}"
    # escalated_to breakdown
    assert overall["escalated_to"].get("critical") == 1, f"overall_risk escalated_to mismatch: {overall['escalated_to']}"

    # The other axes should report zero escalations.
    for axis in ("auth_strength", "capability_breadth"):
        rec = next(item for item in body if item["axis_name"] == axis)
        assert rec["escalated"] == 0, f"{axis} unexpected escalated count: {rec['escalated']}"
        assert rec["escalated_rate"] == 0.0, f"{axis} unexpected escalated_rate: {rec['escalated_rate']}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)