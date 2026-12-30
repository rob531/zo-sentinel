"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services._exemplar.contract   ->  prints PASS / FAIL, exits 0/1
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

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            server_id="srv-1",
            read_date=date(2025, 1, 1),
            init_status="ready",
            tools_status="ok",
            protocol_version="2024-11-05",
            server_name="server one",
            server_version="1.0.0",
            tool_count=3,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-1",
            read_date=date(2025, 1, 2),
            init_status="ready",
            tools_status="ok",
            protocol_version="2024-11-05",
            server_name="server one",
            server_version="1.0.0",
            tool_count=4,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-2",
            read_date=date(2025, 1, 3),
            init_status="pending",
            tools_status="error",
            protocol_version="2025-03-26",
            server_name="server two",
            server_version="2.0.0",
            tool_count=7,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-3",
            read_date=date(2025, 1, 4),
            init_status="ready",
            tools_status="ok",
            protocol_version="2025-03-26",
            server_name="server three",
            server_version="3.0.0",
            tool_count=8,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-4",
            read_date=date(2025, 1, 5),
            init_status="failed",
            tools_status="failed",
            protocol_version=None,
            server_name="server four",
            server_version="4.0.0",
            tool_count=0,
        )
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = _override

    c = TestClient(that_app)
    r = c.get("/api/handshake/protocol-versions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_readings"] == 5, body
    assert len(body["protocol_versions"]) == 2, body
    assert body["servers_without_protocol_version"] == 1, body
    assert abs(sum(item["pct"] for item in body["protocol_versions"]) - 100.0) <= 1.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)