"""contract.py -- acceptance self‑test for escalated_to_outcome_api.

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
overrides the real `get_session` dependency, seeds minimal data and asserts
that the endpoint returns the expected aggregated payload.

Exit code 0 prints ``PASS``; any exception prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys

def run() -> bool:
    """Boot the FastAPI app, seed test data, hit the endpoint and validate."""
    # FastAPI / testing imports
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy / in‑memory SQLite imports
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data‑layer imports (must not be re‑implemented)
    from app.db import get_session
    from app.models import Base, McpLlmAxisScore, McpServerRegistry

    # Router for this service
    from .router import router

    # ------------------------------------------------------------------ #
    # 1️⃣  Build an in‑memory SQLite engine and create tables
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    # Session factory bound to the in‑memory engine
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # 2️⃣  Seed minimal data
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    # Servers
    sess.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    sess.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="LOW"))
    sess.add(McpServerRegistry(server_id="srv3", name="C", risk_tier="MEDIUM"))
    # Axis scores – two escalated rows (different servers) and one non‑escalated
    sess.add(
        McpLlmAxisScore(
            id=1,
            server_id="srv1",
            axis_name="axis1",
            label="labelX",
            model_version="v1",
            escalated=True,
            escalated_to="teamA",
            p_top=0.9,
        )
    )
    sess.add(
        McpLlmAxisScore(
            id=2,
            server_id="srv2",
            axis_name="axis1",
            label="labelY",
            model_version="v1",
            escalated=True,
            escalated_to="teamA",
            p_top=0.85,
        )
    )
    sess.add(
        McpLlmAxisScore(
            id=3,
            server_id="srv3",
            axis_name="axis2",
            label="labelZ",
            model_version="v1",
            escalated=False,
            escalated_to=None,
            p_top=0.4,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # 3️⃣  Dependency override – provide a fresh session per request
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # 4️⃣  Assemble FastAPI app with router and overrides
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # 5️⃣  Exercise the endpoint and assert the contract
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/axis/escalated-to-outcome")
    assert response.status_code == 200, response.text
    body = response.json()

    # total escalated rows
    assert body["total_escalated"] == 2, body

    # by_axis aggregation – we know one group (axis1 / teamA)
    by_axis = body["by_axis"]
    assert isinstance(by_axis, list) and len(by_axis) == 1, body
    axis_entry = by_axis[0]
    assert axis_entry["axis_name"] == "axis1", body
    assert axis_entry["escalated_to"] == "teamA", body
    assert axis_entry["rows"] == 2, body
    assert axis_entry["servers"] == 2, body

    # by_escalated_to aggregation – same single group
    by_to = body["by_escalated_to"]
    assert isinstance(by_to, list) and len(by_to) == 1, body
    to_entry = by_to[0]
    assert to_entry["escalated_to"] == "teamA", body
    assert to_entry["rows"] == 2, body
    assert to_entry["servers"] == 2, body
    tier_mix = to_entry["tier_mix"]
    # tier_mix should reflect the two servers' risk tiers
    assert tier_mix.get("HIGH") == 1, body
    assert tier_mix.get("LOW") == 1, body
    # sum of tier counts equals server count
    assert sum(tier_mix.values()) == to_entry["servers"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 – FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)