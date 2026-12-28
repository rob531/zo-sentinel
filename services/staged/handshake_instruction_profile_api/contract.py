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

Run:  python -m services.staged.handshake_instruction_profile_api.contract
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

    now = datetime.now(timezone.utc).replace(microsecond=0)
    older = now - timedelta(days=1)

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            server_id="srv-null",
            read_date=now.date(),
            observed_at=now,
            instructions=None,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-short",
            read_date=now.date(),
            observed_at=now,
            instructions="short instructions",
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-long",
            read_date=now.date(),
            observed_at=now,
            instructions="x" * 3000,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-duplicate",
            read_date=older.date(),
            observed_at=older,
            instructions="old",
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-duplicate",
            read_date=now.date(),
            observed_at=now,
            instructions="new",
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
    r = c.get("/api/handshake/instruction-profile")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["server_count"] == 4, body
    assert body["reading_count"] == 5, body

    servers = {item["server_id"]: item for item in body["servers"]}
    assert servers["srv-null"]["instruction_chars"] == 0, body
    assert servers["srv-long"]["bucket"] == "long_over_2000", body
    assert servers["srv-duplicate"]["instruction_chars"] == 3, body
    assert servers["srv-duplicate"]["bucket"] == "short_under_500", body

    observed_at = servers["srv-duplicate"]["observed_at"]
    assert observed_at is not None, body
    parsed_observed_at = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    if parsed_observed_at.tzinfo is None:
        parsed_observed_at = parsed_observed_at.replace(tzinfo=timezone.utc)
    assert abs((parsed_observed_at - now).total_seconds()) < 1, body

    empty_session = TestingSession()
    empty_session.query(McpHandshakeReading).delete()
    empty_session.commit()
    empty_session.close()

    r = c.get("/api/handshake/instruction-profile")
    assert r.status_code == 200, r.text
    assert r.json()["server_count"] == 0, r.text
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)