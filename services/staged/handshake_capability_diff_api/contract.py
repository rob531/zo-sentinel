"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity).

Run:  python -m services.staged.handshake_capability_diff_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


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

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    s = TestingSession()
    s.add(
        McpHandshakeReading(
            server_id="srv-capability-diff",
            read_date=now - timedelta(minutes=1),
            init_status="ready",
            tools_status="ready",
            protocol_version="1",
            server_version="1.0.0",
            capabilities='{"a": true, "b": true}',
            tool_count=4,
            tools_sha256="sha256-old",
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-capability-diff",
            read_date=now,
            init_status="ready",
            tools_status="ready",
            protocol_version="1",
            server_version="1.0.0",
            capabilities='{"b": true, "c": true}',
            tool_count=5,
            tools_sha256="sha256-new",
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
    r = c.get(
        "/api/handshake/capability-diff",
        params={"server_id": "srv-capability-diff"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["server_id"] == "srv-capability-diff", body
    assert body["capability_added"] == ["c"], body
    assert body["capability_removed"] == ["a"], body
    assert "tool_count" in body["changed_fields"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)