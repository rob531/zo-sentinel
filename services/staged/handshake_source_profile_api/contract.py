"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.handshake_source_profile_api.contract` -- and a zero
exit is the proof that the service boots, mounts, serves 200, and returns a
schema-valid body over the REAL data layer (overridden to an in-memory SQLite
for hermeticity). A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.handshake_source_profile_api.contract   ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime(2026, 1, 15, 12, 0, 0)

    s = TestingSession()
    s.add(McpHandshakeReading(
        id=1,
        source="github",
        server_id="srv-a",
        server_name="A",
        init_status=1,
        tools_status=1,
        tool_count=5,
        protocol_version="2024-11-05",
        read_date=now - timedelta(days=2),
        observed_at=now - timedelta(days=2),
    ))
    s.add(McpHandshakeReading(
        id=2,
        source="github",
        server_id="srv-b",
        server_name="B",
        init_status=0,
        tools_status=1,
        tool_count=3,
        protocol_version="2024-11-05",
        read_date=now - timedelta(days=1),
        observed_at=now - timedelta(days=1),
    ))
    s.add(McpHandshakeReading(
        id=3,
        source="npm",
        server_id="srv-c",
        server_name="C",
        init_status=1,
        tools_status=0,
        tool_count=2,
        protocol_version="2025-03-26",
        read_date=now,
        observed_at=now,
    ))
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/handshakes/source-profile")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_readings"] == 3, body
    buckets = {b["source"]: b for b in body["by_source"]}
    assert "github" in buckets, body
    assert buckets["github"]["reading_count"] == 2, body
    assert buckets["github"]["avg_tool_count"] > 0, body
    assert buckets["npm"]["reading_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)