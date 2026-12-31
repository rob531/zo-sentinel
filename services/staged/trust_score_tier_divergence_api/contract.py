"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
mounts the router, issues a request and validates the response.
"""

from __future__ import annotations

import sys
from datetime import datetime

def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    # ------------------------------------------------------------------ #
    # In‑memory SQLite setup (mirrors the real DB schema)
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed test data – four rows covering matching and diverging cases
    # ------------------------------------------------------------------ #
    now = datetime.utcnow()
    sess = TestingSession()
    sess.add(
        McpServerRegistry(
            server_id="srv_match_high",
            name="MatchHigh",
            registry_source="test",
            risk_tier="HIGH",
            trust_score=80.0,
            confidence=1.0,
            verdict="OK",
            last_assessed=now,
            last_seen=now,
            scan_count=1,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv_match_low",
            name="MatchLow",
            registry_source="test",
            risk_tier="LOW",
            trust_score=30.0,
            confidence=1.0,
            verdict="OK",
            last_assessed=now,
            last_seen=now,
            scan_count=1,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv_diverge_high_low",
            name="DivergeHighLow",
            registry_source="test",
            risk_tier="LOW",
            trust_score=85.0,
            confidence=1.0,
            verdict="OK",
            last_assessed=now,
            last_seen=now,
            scan_count=1,
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv_diverge_low_high",
            name="DivergeLowHigh",
            registry_source="test",
            risk_tier="HIGH",
            trust_score=20.0,
            confidence=1.0,
            verdict="OK",
            last_assessed=now,
            last_seen=now,
            scan_count=1,
        )
    )
    sess.commit()
    sess.close()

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
    # Build FastAPI app, mount router, apply override
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute test request
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/registry/trust-tier-divergence")
    assert response.status_code == 200, response.text
    body = response.json()

    # ------------------------------------------------------------------ #
    # Validate response shape and content
    # ------------------------------------------------------------------ #
    assert body["total"] == 4, body
    assert isinstance(body.get("pairs"), list), body
    assert isinstance(body.get("divergent_servers"), list), body
    assert body["divergence_count"] == 2, body

    diverging_ids = {srv["server_id"] for srv in body["divergent_servers"]}
    expected = {"srv_diverge_high_low", "srv_diverge_low_high"}
    assert expected.issubset(diverging_ids), f"missing diverging servers: {expected - diverging_ids}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)