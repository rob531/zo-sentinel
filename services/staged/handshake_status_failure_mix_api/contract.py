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
from datetime import date, datetime, timezone


def run() -> bool:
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

    today = date.today()
    now = datetime.now(timezone.utc)

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            id=1,
            read_date=today,
            server_id="srv-1",
            init_status=200,
            tools_status=200,
            protocol_version="2024-11-05",
            tool_count=3,
            observed_at=now,
        )
    )
    s.add(
        McpHandshakeReading(
            id=2,
            read_date=today,
            server_id="srv-2",
            init_status=200,
            tools_status=200,
            protocol_version="2024-11-05",
            tool_count=4,
            observed_at=now,
        )
    )
    s.add(
        McpHandshakeReading(
            id=3,
            read_date=today,
            server_id="srv-3",
            init_status=200,
            tools_status=200,
            protocol_version="2024-11-05",
            tool_count=2,
            observed_at=now,
        )
    )
    s.add(
        McpHandshakeReading(
            id=4,
            read_date=today,
            server_id="srv-4",
            init_status=200,
            tools_status=500,
            protocol_version="2024-11-05",
            tool_count=0,
            observed_at=now,
        )
    )
    s.add(
        McpHandshakeReading(
            id=5,
            read_date=today,
            server_id="srv-5",
            init_status=404,
            tools_status=200,
            protocol_version="2024-11-05",
            tool_count=1,
            observed_at=now,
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

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/handshake/status-failure-mix")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 5, body
    assert sum(item["count"] for item in body["status_pairs"]) == 5, body
    assert body["success_rate"] == 0.6, body
    assert body["degraded_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)