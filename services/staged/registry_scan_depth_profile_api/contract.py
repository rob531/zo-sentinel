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
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpServerRegistry(
                server_id="contract-server-1",
                name="Contract Server 1",
                registry_source="alpha",
                scan_count=0,
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="contract-server-2",
                name="Contract Server 2",
                registry_source="alpha",
                scan_count=1,
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="contract-server-3",
                name="Contract Server 3",
                registry_source="beta",
                scan_count=3,
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="contract-server-4",
                name="Contract Server 4",
                registry_source="beta",
                scan_count=25,
                risk_tier=None,
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/registry/scan-depth-profile")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_servers"] == 4, body
    assert body["distinct_sources"] == 2, body
    assert sum(item["servers"] for item in body["scan_count_histogram"]) == 4, body
    assert body["max_scan_count"] == 25, body
    assert body["never_tiered_count"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)