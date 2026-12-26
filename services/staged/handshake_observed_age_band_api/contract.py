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
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpHandshakeReading

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    readings = [
        McpHandshakeReading(
            observed_at=now - timedelta(days=1),
            read_date=now,
            server_id="srv-1",
            protocol_version="1.0",
        ),
        McpHandshakeReading(
            observed_at=now - timedelta(days=5),
            read_date=now,
            server_id="srv-2",
            protocol_version="1.0",
        ),
        McpHandshakeReading(
            observed_at=now - timedelta(days=40),
            read_date=now,
            server_id="srv-3",
            protocol_version="1.0",
        ),
        McpHandshakeReading(
            observed_at=now - timedelta(days=200),
            read_date=now,
            server_id="srv-4",
            protocol_version="1.0",
        ),
    ]

    s = TestingSession()
    s.add_all(readings)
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
    r = c.get("/api/handshake/observed-age-band")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 4, body

    bands = {band["band"]: band["count"] for band in body["bands"]}
    assert bands["0-1d"] == 1, body
    assert bands["over-90d"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)