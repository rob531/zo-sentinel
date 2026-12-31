"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.mcp_handshake_www_auth_mix_api.contract
      ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import date

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    today = date.today().isoformat()
    s = TestingSession()
    s.add(McpHandshakeReading(
        server_id="srv-null",
        read_date=today,
        init_status=200,
        tools_status=200,
        protocol_version="2025-06-18",
        server_name="No Auth Server",
        server_version="1.0.0",
        www_auth=None,
        tool_count=3,
        source="probe",
    ))
    s.add(McpHandshakeReading(
        server_id="srv-bearer",
        read_date=today,
        init_status=200,
        tools_status=200,
        protocol_version="2025-06-18",
        server_name="Bearer Server",
        server_version="1.0.0",
        www_auth="Bearer abc",
        tool_count=5,
        source="probe",
    ))
    s.add(McpHandshakeReading(
        server_id="srv-basic",
        read_date=today,
        init_status=200,
        tools_status=200,
        protocol_version="2025-06-18",
        server_name="Basic Server",
        server_version="1.0.0",
        www_auth="Basic xyz",
        tool_count=2,
        source="probe",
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
    r = c.get("/api/handshake/www-auth-mix")
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["days"] == 30, body
    assert body["total_handshakes"] == 3, body
    assert body["init_failures"] == 0, body

    buckets = {b["bucket"]: b for b in body["buckets"]}
    assert "bearer" in buckets, body
    assert buckets["bearer"]["count"] == 1, body
    assert "absent" in buckets, body
    assert buckets["absent"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)