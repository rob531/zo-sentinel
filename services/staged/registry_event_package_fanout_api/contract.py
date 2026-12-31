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

Run:  python -m services.staged.registry_event_package_fanout_api.contract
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
    from app.models import Base, McpRegistryEvent

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    published_at = datetime(2024, 1, 1, 12, 0, 0)
    observed_at = datetime(2024, 1, 1, 12, 5, 0)

    session = TestingSession()
    session.add_all(
        [
            McpRegistryEvent(
                id=1,
                registry_name="npm",
                version="1.0.0",
                server_id="server-a",
                published_at=published_at,
                remote_host="registry.example",
                remote_path="/shared-package",
                registry_type="npm",
                ecosystem="npm",
                package="shared-package",
                source="registry",
                observed_at=observed_at,
            ),
            McpRegistryEvent(
                id=2,
                registry_name="npm",
                version="1.0.1",
                server_id="server-b",
                published_at=published_at,
                remote_host="registry.example",
                remote_path="/shared-package",
                registry_type="npm",
                ecosystem="npm",
                package="shared-package",
                source="registry",
                observed_at=observed_at,
            ),
            McpRegistryEvent(
                id=3,
                registry_name="npm",
                version="2.0.0",
                server_id="server-c",
                published_at=published_at,
                remote_host="registry.example",
                remote_path="/single-package",
                registry_type="npm",
                ecosystem="npm",
                package="single-package",
                source="registry",
                observed_at=observed_at,
            ),
            McpRegistryEvent(
                id=4,
                registry_name="npm",
                version="2.0.1",
                server_id="server-c",
                published_at=published_at,
                remote_host="registry.example",
                remote_path="/single-package",
                registry_type="npm",
                ecosystem="npm",
                package="single-package",
                source="registry",
                observed_at=observed_at,
            ),
        ]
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
    response = client.get("/api/registry-events/package-fanout")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["package_count"] == 2, body
    assert body["max_fanout"] == 2, body

    shared_package = next(
        row for row in body["packages"] if row["package"] == "shared-package"
    )
    assert shared_package["distinct_servers"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)