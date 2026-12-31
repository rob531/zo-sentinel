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

Run:  python -m services.staged.registry_event_package_distinct_api.contract
"""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpRegistryEvent

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="npm",
                version="1.0.0",
                ecosystem="npm",
                package="alpha",
                server_id="srv-npm-1",
            ),
            McpRegistryEvent(
                id=2,
                registry_name="npm",
                version="1.1.0",
                ecosystem="npm",
                package="beta",
                server_id="srv-npm-2",
            ),
            McpRegistryEvent(
                id=3,
                registry_name="npm",
                version="1.2.0",
                ecosystem="npm",
                package=None,
                server_id="srv-npm-1",
            ),
            McpRegistryEvent(
                id=4,
                registry_name="pypi",
                version="2.0.0",
                ecosystem="pypi",
                package="gamma",
                server_id="srv-pypi-1",
            ),
            McpRegistryEvent(
                id=5,
                registry_name="pypi",
                version="2.1.0",
                ecosystem="pypi",
                package="gamma",
                server_id="srv-pypi-2",
            ),
        ]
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

    client = TestClient(app)
    response = client.get("/api/registry-events/package-distinct")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_events"] == 5, body

    ecosystems = {entry["ecosystem"]: entry for entry in body["ecosystems"]}
    npm = ecosystems["npm"]
    assert npm["unpackaged_events"] == 1, body
    assert npm["distinct_packages"] == 2, body
    assert npm["events"] == 3, body
    assert ecosystems["pypi"]["distinct_packages"] == 1, body
    assert ecosystems["pypi"]["events"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)