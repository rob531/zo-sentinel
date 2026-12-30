"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts, serves 200 and returns a schema‑valid body,
the script prints ``PASS`` and exits 0. Any exception causes ``FAIL`` and
exit 1.
"""
from __future__ import annotations

import sys
from datetime import date

def run() -> bool:
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLite in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real data‑layer imports (must not be stubbed)
    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    # Router for this service
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite DB that mirrors the real schema
    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed the DB with deterministic rows
    s = TestingSession()
    # Row 1 – protocol_version "2024-11-05", tool_count 4
    s.add(
        McpHandshakeReading(
            id=1,
            read_date=date(2024, 11, 5),
            server_id="srv-a",
            init_status=0,
            tool_count=4,
            protocol_version="2024-11-05",
        )
    )
    # Row 2 – same protocol_version, tool_count 6
    s.add(
        McpHandshakeReading(
            id=2,
            read_date=date(2024, 11, 5),
            server_id="srv-b",
            init_status=0,
            tool_count=6,
            protocol_version="2024-11-05",
        )
    )
    # Row 3 – NULL protocol_version
    s.add(
        McpHandshakeReading(
            id=3,
            read_date=date(2024, 11, 6),
            server_id="srv-c",
            init_status=0,
            tool_count=2,
            protocol_version=None,
        )
    )
    s.commit()
    s.close()

    # ------------------------------------------------------------------ #
    # Dependency override so the service uses the in‑memory session
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app, mount router, inject override
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Exercise the endpoint
    client = TestClient(app)
    resp = client.get("/api/handshake/protocol-versions")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Total observations must equal number of seeded rows
    assert body["total_observations"] == 3, body

    # Find the bucket for protocol_version "2024-11-05"
    version_bucket = next(
        (v for v in body["versions"] if v["protocol_version"] == "2024-11-05"), None
    )
    assert version_bucket is not None, body
    assert version_bucket["observations"] == 2, version_bucket
    assert version_bucket["avg_tool_count"] == 5.0, version_bucket

    # Ensure a bucket with a NULL protocol_version exists
    null_bucket = next(
        (v for v in body["versions"] if v["protocol_version"] is None), None
    )
    assert null_bucket is not None, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)