"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
mounts the router, and asserts that the endpoint returns the expected
aggregated data.

Exit code 0 → PASS, non‑zero → FAIL.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy utilities for an in‑memory SQLite DB
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer (must be used, not a stub)
    from app.db import get_session
    from app.models import Base, McpScoreDispute

    # Service router
    from .router import router

    # ------------------------------------------------------------------
    # 1️⃣  Build an in‑memory SQLite engine and create the schema.
    # ------------------------------------------------------------------
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------
    # 2️⃣  Seed four dispute rows:
    #    • 2 resolved (different reason categories)
    #    • 2 open, one of which is >30 days old (stale)
    # ------------------------------------------------------------------
    now = datetime.utcnow()
    sess = TestingSession()

    # Resolved dispute 1
    sess.add(
        McpScoreDispute(
            id=1,
            server_id="srvA",
            submitted_by="user1",
            proposed_overall_risk=0.2,
            proposed_axes="axis1",
            reason_category="spam",
            status="RESOLVED",
            explanation="explanation 1",
            created_at=now - timedelta(days=2, hours=5),
            resolved_at=now - timedelta(days=2),
        )
    )
    # Resolved dispute 2
    sess.add(
        McpScoreDispute(
            id=2,
            server_id="srvB",
            submitted_by="user2",
            proposed_overall_risk=0.5,
            proposed_axes="axis2",
            reason_category="policy",
            status="RESOLVED",
            explanation="explanation 2",
            created_at=now - timedelta(days=4, hours=3),
            resolved_at=now - timedelta(days=3, hours=20),
        )
    )
    # Open dispute (recent)
    sess.add(
        McpScoreDispute(
            id=3,
            server_id="srvC",
            submitted_by="user3",
            proposed_overall_risk=0.7,
            proposed_axes="axis3",
            reason_category="spam",
            status="OPEN",
            explanation="explanation 3",
            created_at=now - timedelta(days=5),
            resolved_at=None,
        )
    )
    # Open dispute (stale >30 days)
    sess.add(
        McpScoreDispute(
            id=4,
            server_id="srvD",
            submitted_by="user4",
            proposed_overall_risk=0.9,
            proposed_axes="axis4",
            reason_category="policy",
            status="OPEN",
            explanation="explanation 4",
            created_at=now - timedelta(days=40),
            resolved_at=None,
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------
    # 3️⃣  Dependency override so the service uses the in‑memory DB.
    # ------------------------------------------------------------------
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------
    # 4️⃣  Build FastAPI app, mount router, apply override.
    # ------------------------------------------------------------------
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------
    # 5️⃣  Execute the request and assert the contract.
    # ------------------------------------------------------------------
    client = TestClient(app)
    response = client.get("/api/disputes/outcomes")
    assert response.status_code == 200, response.text
    body = response.json()

    # total count
    assert body["total"] == 4, body

    # status breakdown
    by_status = body.get("by_status", {})
    assert by_status.get("OPEN") == 2, body
    assert by_status.get("RESOLVED") == 2, body

    # stale open count
    assert body.get("stale_open_count") == 1, body

    # median resolution hours must be a number (we have two resolved rows)
    median = body.get("median_resolution_hours")
    assert isinstance(median, (float, int)), body

    # reason breakdown (optional, just ensure structure)
    assert isinstance(body.get("by_reason"), list), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)