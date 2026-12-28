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

Run:  python -m services.staged.tool_snapshot_server_coverage_api.contract
       ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="srv1", name="Server One"))
    session.add(McpServerRegistry(server_id="srv2", name="Server Two"))
    session.add(McpServerRegistry(server_id="srv3", name="Server Three"))

    now = datetime.now(timezone.utc)
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            tool_name="alpha",
            read_date=now,
            source="contract",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv1",
            tool_name="beta",
            read_date=now,
            source="contract",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv2",
            tool_name="gamma",
            read_date=now,
            source="contract",
        )
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/tools/snapshot-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["servers_total"] == 3, body
    assert body["servers_with_tools"] == 2, body
    assert body["servers_without_tools"] == 1, body

    srv1 = next(item for item in body["per_server"] if item["server_id"] == "srv1")
    assert srv1["tool_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)