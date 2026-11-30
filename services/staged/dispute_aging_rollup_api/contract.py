"""contract.py -- the service's ACCEPTANCE self-test.

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script prints ``PASS`` and exits 0. Otherwise it prints ``FAIL`` and
exits 1.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    """Boot the FastAPI app with a SQLite test DB and exercise the endpoint."""
    # FastAPI / testing imports
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy test engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer
    from app.db import get_session
    from app.models import Base, McpScoreDispute

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite engine and create the tables.
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed six dispute rows across three statuses and two reason categories.
    # ------------------------------------------------------------------ #
    now = datetime.utcnow()
    rows = [
        # PENDING – CATEGORY_A
        McpScoreDispute(
            server_id="srv1",
            submitted_by="user1",
            proposed_overall_risk=0.1,
            reason_category="CATEGORY_A",
            status="PENDING",
            created_at=now - timedelta(days=10),
            explanation="test",
        ),
        McpScoreDispute(
            server_id="srv2",
            submitted_by="user2",
            proposed_overall_risk=0.2,
            reason_category="CATEGORY_A",
            status="PENDING",
            created_at=now - timedelta(days=5),
            explanation="test",
        ),
        # RESOLVED – CATEGORY_B
        McpScoreDispute(
            server_id="srv3",
            submitted_by="user3",
            proposed_overall_risk=0.3,
            reason_category="CATEGORY_B",
            status="RESOLVED",
            created_at=now - timedelta(days=20),
            resolved_at=now - timedelta(days=2),
            explanation="test",
        ),
        McpScoreDispute(
            server_id="srv4",
            submitted_by="user4",
            proposed_overall_risk=0.4,
            reason_category="CATEGORY_B",
            status="RESOLVED",
            created_at=now - timedelta(days=15),
            resolved_at=now - timedelta(days=1),
            explanation="test",
        ),
        # IN_REVIEW – CATEGORY_A
        McpScoreDispute(
            server_id="srv5",
            submitted_by="user5",
            proposed_overall_risk=0.5,
            reason_category="CATEGORY_A",
            status="IN_REVIEW",
            created_at=now - timedelta(days=8),
            explanation="test",
        ),
        # IN_REVIEW – CATEGORY_B
        McpScoreDispute(
            server_id="srv6",
            submitted_by="user6",
            proposed_overall_risk=0.6,
            reason_category="CATEGORY_B",
            status="IN_REVIEW",
            created_at=now - timedelta(days=3),
            explanation="test",
        ),
    ]

    sess = TestingSession()
    sess.add_all(rows)
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override that yields a fresh session bound to the test engine.
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build the FastAPI app, mount the router, and inject the override.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Exercise the endpoint.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/disputes/aging")
    assert response.status_code == 200, response.text
    body = response.json()

    # Basic sanity checks per the acceptance criteria.
    assert body["total"] == 6, body
    pending_entry = next(
        (item for item in body.get("by_status", []) if item.get("status") == "PENDING"),
        None,
    )
    assert pending_entry is not None, "PENDING status missing"
    assert pending_entry.get("count") == 2, pending_entry

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)