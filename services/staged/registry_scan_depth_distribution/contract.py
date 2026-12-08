"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs `python -m services.staged.registry_scan_depth_distribution.contract`
to verify the service boots, mounts, serves 200, and returns a schema‑valid
body over the REAL data layer (overridden to an in‑memory SQLite for
hermeticity). A zero exit code indicates PASS.
"""
from __future__ import annotations

import sys
from typing import Generator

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
    # In‑memory SQLite setup (overrides the real Postgres session)
    # ------------------------------------------------------------------ #
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed test data
    # ------------------------------------------------------------------ #
    s = TestingSession()
    s.add(
        McpServerRegistry(
            server_id="srv0",
            name="Server 0",
            registry_source="srcA",
            risk_tier="MEDIUM",
            scan_count=0,
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv1",
            name="Server 1",
            registry_source="srcA",
            risk_tier="MEDIUM",
            scan_count=1,
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv2",
            name="Server 2",
            registry_source="srcB",
            risk_tier="MEDIUM",
            scan_count=3,
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv3",
            name="Server 3",
            registry_source="srcB",
            risk_tier="MEDIUM",
            scan_count=12,
        )
    )
    s.commit()
    s.close()

    # ------------------------------------------------------------------ #
    # Dependency override to use the in‑memory session
    # ------------------------------------------------------------------ #
    def _override() -> Generator[TestingSession, None, None]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app for the test
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute request and validate response shape
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    resp = client.get("/api/registry/scan-depth")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # total servers
    assert body["total_servers"] == 4, body

    # unscanned (scan_count == 0)
    assert body["unscanned_count"] == 1, body

    # bucket "10+"
    bucket_10p = next(
        (b for b in body["buckets"] if b["bucket"] == "10+"), None
    )
    assert bucket_10p is not None, body
    assert bucket_10p["count"] == 1, body
    assert "srv3" in bucket_10p["servers"], body

    # source mix length
    assert isinstance(body.get("source_mix"), list), body
    assert len(body["source_mix"]) == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)