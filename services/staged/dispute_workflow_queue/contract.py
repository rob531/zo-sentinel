"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
overrides the real DB dependency, seeds minimal data and asserts that the
endpoint returns the expected payload.

Usage:
    python -m services.staged.dispute_workflow_queue.contract
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLite in‑memory engine for hermetic testing
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer (must be used, not a stub)
    from app.db import get_session
    from app.models import Base, McpScoreDispute, McpServerRegistry

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Set up an in‑memory SQLite DB that mirrors the real schema
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed minimal data: 2 servers, 4 disputes across 3 statuses
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    # Servers
    sess.add(McpServerRegistry(server_id="srv1", name="Alpha", risk_tier="HIGH"))
    sess.add(McpServerRegistry(server_id="srv2", name="Beta", risk_tier="LOW"))
    sess.flush()  # obtain PKs if needed (not needed here)

    now = datetime.utcnow()
    # Disputes
    disputes = [
        McpScoreDispute(
            id=1,
            server_id="srv1",
            submitted_by="alice@example.com",
            proposed_overall_risk="MEDIUM",
            reason_category="CATEGORY_A",
            status="OPEN",
            created_at=now - timedelta(days=10),
            explanation="test dispute 1",
        ),
        McpScoreDispute(
            id=2,
            server_id="srv1",
            submitted_by="bob@example.com",
            proposed_overall_risk="HIGH",
            reason_category="CATEGORY_B",
            status="OPEN",
            created_at=now - timedelta(days=5),
            explanation="test dispute 2",
        ),
        McpScoreDispute(
            id=3,
            server_id="srv2",
            submitted_by="carol@example.com",
            proposed_overall_risk="LOW",
            reason_category="CATEGORY_C",
            status="RESOLVED",
            created_at=now - timedelta(days=20),
            resolved_at=now - timedelta(days=2),
            explanation="test dispute 3",
        ),
        McpScoreDispute(
            id=4,
            server_id="srv2",
            submitted_by="dave@example.com",
            proposed_overall_risk="CRITICAL",
            reason_category="CATEGORY_D",
            status="REJECTED",
            created_at=now - timedelta(days=15),
            explanation="test dispute 4",
        ),
    ]
    sess.add_all(disputes)
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override that yields a session bound to the in‑memory DB
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app with router and overridden DB dependency
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Run acceptance assertions via TestClient
    # ------------------------------------------------------------------ #
    client = TestClient(app)

    # Base request – no query params
    resp = client.get("/api/disputes/queue")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 4, body
    assert sum(body["by_status"].values()) == 4, body

    # Filter by status=OPEN
    resp_open = client.get("/api/disputes/queue?status=OPEN")
    assert resp_open.status_code == 200, resp_open.text
    open_body = resp_open.json()
    assert all(item["status"] == "OPEN" for item in open_body["items"]), open_body
    # There are exactly 2 OPEN disputes in the seed data
    assert len(open_body["items"]) == 2, open_body

    # Limit=1
    resp_limit = client.get("/api/disputes/queue?limit=1")
    assert resp_limit.status_code == 200, resp_limit.text
    limit_body = resp_limit.json()
    assert len(limit_body["items"]) == 1, limit_body

    # Verify required fields exist in each returned item
    required_keys = {"id", "server_id", "created_at"}
    for item in body["items"]:
        missing = required_keys - item.keys()
        assert not missing, f"Missing keys {missing} in item {item}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)