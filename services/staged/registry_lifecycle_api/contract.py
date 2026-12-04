"""contract.py -- acceptance self‑test for the registry_lifecycle_api service.

The test spins up an in‑memory SQLite database, seeds it with four
`McpServerRegistry` rows representing the four lifecycle buckets, overrides the
real DB session with the test session, mounts the service router and verifies
that the `/api/registry/lifecycle` endpoint returns the expected bucketed
results.

Run:
    python -m services.staged.registry_lifecycle_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    """Execute the self‑test.

    Returns:
        True on success (the caller prints ``PASS``), otherwise raises.
    """
    # ------------------------------------------------------------------ imports
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    # router defined by the service under test
    from .router import router

    # ---------------------------------------------------------- in‑memory DB
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------ seed data
    now = datetime.utcnow()
    sess = TestingSession()
    sess.add(
        McpServerRegistry(
            server_id="srv_fresh",
            name="Fresh Server",
            registry_source="test",
            first_seen=now - timedelta(days=2),
            last_seen=now - timedelta(days=1),
            last_scanned=now - timedelta(days=1),
            last_assessed=now - timedelta(days=1),
            scan_count=1,
            verdict="OK",
            risk_tier="LOW",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv_stale",
            name="Stale Server",
            registry_source="test",
            first_seen=now - timedelta(days=12),
            last_seen=now - timedelta(days=10),
            last_scanned=now - timedelta(days=10),
            last_assessed=now - timedelta(days=10),
            scan_count=2,
            verdict="OK",
            risk_tier="MEDIUM",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv_dormant",
            name="Dormant Server",
            registry_source="test",
            first_seen=now - timedelta(days=50),
            last_seen=now - timedelta(days=45),
            last_scanned=now - timedelta(days=45),
            last_assessed=now - timedelta(days=45),
            scan_count=3,
            verdict="OK",
            risk_tier="HIGH",
        )
    )
    sess.add(
        McpServerRegistry(
            server_id="srv_dead",
            name="Dead Server",
            registry_source="test",
            first_seen=now - timedelta(days=210),
            last_seen=None,                     # null last_seen → dead bucket
            last_scanned=None,
            last_assessed=None,
            scan_count=0,
            verdict="UNKNOWN",
            risk_tier="CRITICAL",
        )
    )
    sess.commit()
    sess.close()

    # ---------------------------------------------------------- dependency override
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # --------------------------------------------------------------- FastAPI
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # --------------------------------------------------------------- client
    client = TestClient(app)
    response = client.get("/api/registry/lifecycle")
    assert response.status_code == 200, response.text
    body = response.json()

    # --------------------------------------------------------------- assertions
    assert body.get("total") == 4, f"unexpected total: {body}"
    buckets = {b["bucket"]: b for b in body.get("buckets", [])}
    # expected bucket names
    expected = {
        "fresh": "srv_fresh",
        "stale": "srv_stale",
        "dormant": "srv_dormant",
        "dead": "srv_dead",
    }
    for bucket_name, server_id in expected.items():
        assert bucket_name in buckets, f"missing bucket {bucket_name}"
        bucket = buckets[bucket_name]
        assert bucket.get("count") == 1, f"bucket {bucket_name} count mismatch"
        servers = bucket.get("servers", [])
        assert any(s["server_id"] == server_id for s in servers), (
            f"{server_id} not found in bucket {bucket_name}"
        )
        # ensure days_since_last_seen field exists
        for s in servers:
            assert "days_since_last_seen" in s, f"missing days_since_last_seen for {s}"
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)