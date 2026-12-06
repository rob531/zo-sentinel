"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
overrides the real DB dependency, seeds test data, calls the endpoint and
asserts the expected response.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session, Base
    from app.models import McpServerRegistry

    from .router import router

    # ------------------------------------------------------------------ #
    # In‑memory SQLite setup
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed test data (4 servers, 2 registry sources)
    # ------------------------------------------------------------------ #
    now = datetime.utcnow()
    sess = TestingSession()
    sess.add(
        McpServerRegistry(
            server_id="srv1",
            name="Server 1",
            registry_source="sourceA",
            scan_count=1,
            last_scanned=now - timedelta(days=10),
            last_seen=now,
            first_seen=now - timedelta(days=100),
            risk_tier="LOW",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv2",
            name="Server 2",
            registry_source="sourceA",
            scan_count=0,
            last_scanned=None,
            last_seen=now,
            first_seen=now - timedelta(days=100),
            risk_tier="LOW",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv3",
            name="Server 3",
            registry_source="sourceB",
            scan_count=1,
            last_scanned=now - timedelta(days=90),   # stale scanned (>30d)
            last_seen=now - timedelta(days=8),      # stale seen (>7d)
            first_seen=now - timedelta(days=200),
            risk_tier="HIGH",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv4",
            name="Server 4",
            registry_source="sourceB",
            scan_count=1,
            last_scanned=now - timedelta(days=5),
            last_seen=now,
            first_seen=now - timedelta(days=200),
            risk_tier="HIGH",
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override for the FastAPI app
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute request and validate response
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/registry/scan-coverage")
    assert response.status_code == 200, response.text
    body = response.json()

    # basic shape
    assert "generated_at" in body, body
    sources = body.get("sources")
    assert isinstance(sources, list) and len(sources) == 2, body

    # locate sourceA entry
    src_a = next((s for s in sources if s.get("registry_source") == "sourceA"), None)
    assert src_a is not None, body
    assert src_a.get("never_scanned", 0) >= 1, src_a
    # coverage_pct is rounded to three decimal places
    assert abs(src_a.get("coverage_pct", 0) - 0.5) < 1e-3, src_a

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)