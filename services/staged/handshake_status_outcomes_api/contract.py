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

Run:  python -m services.staged.handshake_status_outcomes_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime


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
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    observed_at = datetime.utcnow()
    s = testing_session()
    s.add_all(
        [
            McpHandshakeReading(
                server_id="srv-1",
                init_status=200,
                tools_status=500,
                protocol_version="2024-11-05",
                source=None,
                observed_at=observed_at,
                read_date=observed_at,
            ),
            McpHandshakeReading(
                server_id="srv-2",
                init_status=200,
                tools_status=200,
                protocol_version="2024-11-05",
                source="registry-a",
                observed_at=observed_at,
                read_date=observed_at,
            ),
            McpHandshakeReading(
                server_id="srv-3",
                init_status=201,
                tools_status=200,
                protocol_version="2024-11-05",
                source="registry-a",
                observed_at=observed_at,
                read_date=observed_at,
            ),
            McpHandshakeReading(
                server_id="srv-4",
                init_status=201,
                tools_status=200,
                protocol_version="2024-11-05",
                source="registry-b",
                observed_at=observed_at,
                read_date=observed_at,
            ),
            McpHandshakeReading(
                server_id="foreign-1",
                init_status=202,
                tools_status=200,
                protocol_version="2024-11-05",
                source="foreign",
                observed_at=observed_at,
                read_date=observed_at,
            ),
            McpHandshakeReading(
                server_id="foreign-2",
                init_status=202,
                tools_status=200,
                protocol_version="2024-11-05",
                source="foreign",
                observed_at=observed_at,
                read_date=observed_at,
            ),
        ]
    )
    s.commit()
    s.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/handshake/status-outcomes")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_readings"] == 6, body

    init_200 = next(row for row in body["by_init_status"] if row["status"] == 200)
    assert init_200["servers"] == 2, body
    assert any(row["status"] == 500 for row in body["by_tools_status"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)