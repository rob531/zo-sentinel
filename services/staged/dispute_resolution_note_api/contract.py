"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
Seeds three disputes and asserts the response shape and counts.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # In‑memory SQLite engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer
    from app.db import get_session
    from app.models import Base, McpScoreDispute

    # Service router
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
    # Seed three disputes
    # ------------------------------------------------------------------ #
    now = datetime.utcnow()
    s = TestingSession()
    s.add(
        McpScoreDispute(
            id=1,
            server_id="srv1",
            submitted_by="user1",
            proposed_overall_risk=0.1,
            proposed_axes={},
            reason_category="catA",
            explanation="explanation A",
            status="OPEN",
            admin_note=None,
            public_reason=None,
            created_at=now - timedelta(hours=5),
            resolved_at=None,
        )
    )
    s.add(
        McpScoreDispute(
            id=2,
            server_id="srv2",
            submitted_by="user2",
            proposed_overall_risk=0.2,
            proposed_axes={},
            reason_category="catB",
            explanation="explanation B",
            status="RESOLVED",
            admin_note="admin note",
            public_reason="public reason",
            created_at=now - timedelta(hours=4),
            resolved_at=now - timedelta(hours=2),
        )
    )
    s.add(
        McpScoreDispute(
            id=3,
            server_id="srv3",
            submitted_by="user3",
            proposed_overall_risk=0.3,
            proposed_axes={},
            reason_category="catC",
            explanation="explanation C",
            status="RESOLVED",
            admin_note=None,
            public_reason=None,
            created_at=now - timedelta(hours=3),
            resolved_at=now - timedelta(hours=1),
        )
    )
    s.commit()
    s.close()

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
    resp = client.get("/api/disputes/resolution-notes")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # ------------------------------------------------------------------ #
    # Assertions per contract
    # ------------------------------------------------------------------ #
    assert body["total_disputes"] == 3, body
    # find RESOLVED entry
    resolved_entry = next(
        (st for st in body["statuses"] if st["status"] == "RESOLVED"), None
    )
    assert resolved_entry is not None, body
    assert resolved_entry["count"] == 2, resolved_entry
    assert resolved_entry["with_admin_note"] == 1, resolved_entry
    assert resolved_entry["mean_resolution_hours"] is not None, resolved_entry

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)