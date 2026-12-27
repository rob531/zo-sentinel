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

Run:  python -m services.staged.mcp_registry_events_ecosystem_mix_api.contract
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
    from app.models import Base, McpRegistryEvent

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="npm",
                version="1.0.0",
                server_id="server-1",
                ecosystem="npm",
                package="example-a",
                observed_at=datetime(2024, 1, 1, tzinfo=timezone.utc),
            ),
            McpRegistryEvent(
                id=2,
                registry_name="npm",
                version="1.1.0",
                server_id="server-2",
                ecosystem="npm",
                package="example-b",
                observed_at=datetime(2024, 1, 2, tzinfo=timezone.utc),
            ),
            McpRegistryEvent(
                id=3,
                registry_name="pypi",
                version="2.0.0",
                server_id="server-1",
                ecosystem="pypi",
                package="example-c",
                observed_at=datetime(2024, 1, 3, tzinfo=timezone.utc),
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry-events/ecosystem-mix")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 3, body
    assert len(body["ecosystems"]) == 2, body
    npm = next(item for item in body["ecosystems"] if item["ecosystem"] == "npm")
    assert npm["events"] == 2, body
    assert npm["distinct_servers"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)