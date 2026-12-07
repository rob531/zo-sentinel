"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
seeds minimal data, hits the endpoint and validates the response.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    """Boot the service, seed data, hit the endpoint and validate."""
    # FastAPI and testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy core for an in‑memory SQLite engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer
    from app.db import get_session
    from app.models import Base, McpServerRegistry, McpScoreDispute

    # Router for the service under test
    from .router import router

    # ------------------------------------------------------------------
    # 1️⃣  Build an in‑memory SQLite engine and create tables
    # ------------------------------------------------------------------
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------
    # 2️⃣  Seed minimal data
    # ------------------------------------------------------------------
    sess = TestingSession()
    # Servers (risk tiers)
    sess.add(McpServerRegistry(server_id="srv1", name="Server One", risk_tier="HIGH"))
    sess.add(McpServerRegistry(server_id="srv2", name="Server Two", risk_tier="LOW"))
    sess.flush()  # obtain PKs if needed (not required here)

    now = datetime.utcnow()
    # Disputes – 4 rows, 2 reason categories, 2 risk tiers
    disputes = [
        McpScoreDispute(
            id=1,
            server_id="srv1",
            reason_category="spam",
            proposed_overall_risk=5,
            explanation="spam example",
            submitted_by="user1",
            status="open",
            created_at=now - timedelta(days=2),
        ),
        McpScoreDispute(
            id=2,
            server_id="srv1",
            reason_category="spam",
            proposed_overall_risk=3,
            explanation="spam resolved",
            submitted_by="user2",
            status="resolved",
            created_at=now - timedelta(days=5),
        ),
        McpScoreDispute(
            id=3,
            server_id="srv2",
            reason_category="policy",
            proposed_overall_risk=4,
            explanation="policy example",
            submitted_by="user3",
            status="open",
            created_at=now - timedelta(days=1),
        ),
        McpScoreDispute(
            id=4,
            server_id="srv2",
            reason_category="policy",
            proposed_overall_risk=2,
            explanation="policy resolved",
            submitted_by="user4",
            status="resolved",
            created_at=now - timedelta(days=3),
        ),
    ]
    sess.add_all(disputes)
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------
    # 3️⃣  Dependency override so the service uses the in‑memory DB
    # ------------------------------------------------------------------
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------
    # 4️⃣  Build FastAPI app, mount router, apply override
    # ------------------------------------------------------------------
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------
    # 5️⃣  Exercise the endpoint and assert the payload
    # ------------------------------------------------------------------
    client = TestClient(app)
    response = client.get("/api/disputes/reason-tier-breakdown")
    assert response.status_code == 200, response.text
    payload = response.json()

    # total count
    assert payload.get("total") == 4, payload

    # by_reason aggregation
    by_reason = {item["reason_category"]: item for item in payload.get("by_reason", [])}
    assert by_reason["spam"]["count"] == 2, payload
    assert by_reason["spam"]["open_count"] == 1, payload
    assert by_reason["spam"]["resolved_count"] == 1, payload
    assert by_reason["policy"]["count"] == 2, payload
    assert by_reason["policy"]["open_count"] == 1, payload
    assert by_reason["policy"]["resolved_count"] == 1, payload

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)