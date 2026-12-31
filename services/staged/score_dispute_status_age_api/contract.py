"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
overrides the real DB dependency, seeds test data, calls the endpoint and
asserts the expected response shape.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpScoreDispute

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
    # Seed deterministic test data (5 rows, 3 statuses, 2 open)
    # ------------------------------------------------------------------ #
    sess = TestingSession()
    # Open disputes (resolved_at = NULL)
    sess.add(
        McpScoreDispute(
            id=1,
            explanation="explanation 1",
            proposed_overall_risk=0.1,
            reason_category="catA",
            server_id="srv1",
            status="OPEN",
            submitted_by="user1",
            created_at=datetime(2025, 12, 31, 0, 0, 0, tzinfo=timezone.utc),
            resolved_at=None,
        )
    )
    sess.add(
        McpScoreDispute(
            id=2,
            explanation="explanation 2",
            proposed_overall_risk=0.2,
            reason_category="catB",
            server_id="srv2",
            status="OPEN",
            submitted_by="user2",
            created_at=datetime(2025, 12, 30, 0, 0, 0, tzinfo=timezone.utc),
            resolved_at=None,
        )
    )
    # Resolved disputes (resolved_at NOT NULL)
    sess.add(
        McpScoreDispute(
            id=3,
            explanation="explanation 3",
            proposed_overall_risk=0.3,
            reason_category="catA",
            server_id="srv3",
            status="CLOSED",
            submitted_by="user3",
            created_at=datetime(2025, 12, 15, 0, 0, 0, tzinfo=timezone.utc),
            resolved_at=datetime(2025, 12, 20, 0, 0, 0, tzinfo=timezone.utc),
        )
    )
    sess.add(
        McpScoreDispute(
            id=4,
            explanation="explanation 4",
            proposed_overall_risk=0.4,
            reason_category="catC",
            server_id="srv4",
            status="PENDING",
            submitted_by="user4",
            created_at=datetime(2025, 11, 1, 0, 0, 0, tzinfo=timezone.utc),
            resolved_at=datetime(2025, 11, 10, 0, 0, 0, tzinfo=timezone.utc),
        )
    )
    sess.add(
        McpScoreDispute(
            id=5,
            explanation="explanation 5",
            proposed_overall_risk=0.5,
            reason_category="catB",
            server_id="srv5",
            status="CLOSED",
            submitted_by="user5",
            created_at=datetime(2025, 10, 5, 0, 0, 0, tzinfo=timezone.utc),
            resolved_at=datetime(2025, 10, 15, 0, 0, tzinfo=timezone.utc),
        )
    )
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
    # Build FastAPI app with router and overridden DB dependency
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute test request
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get(
        "/api/disputes/status-age?as_of=2026-01-01T00:00:00Z"
    )
    assert response.status_code == 200, response.text
    body = response.json()

    # ------------------------------------------------------------------ #
    # Assertions per acceptance criteria
    # ------------------------------------------------------------------ #
    assert body["total"] == 5, body
    # Find the entry for the OPEN status
    open_entry = next(
        (item for item in body.get("by_status", []) if item.get("status") == "OPEN"),
        None,
    )
    assert open_entry is not None, "OPEN status entry missing"
    assert open_entry["count"] == 2, open_entry
    median = open_entry["median_open_age_hours"]
    assert isinstance(median, (float, int)), f"median not numeric: {median}"
    assert median >= 0, f"median negative: {median}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)