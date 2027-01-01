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

Run:  python -m services.staged.identity_canonical_fanout_api.contract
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
    from app.models import Base, McpServerRegistry, ServerIdentity

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="canonical-a", name="Canonical A", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="canonical-b", name="Canonical B", risk_tier="LOW"))
    session.add(
        ServerIdentity(
            server_id="alias-1",
            base_key="alias-1",
            canonical_server_id="canonical-a",
            identity_class="hostname",
            identity_key="alias-1.example",
            rule="exact_hostname",
        )
    )
    session.add(
        ServerIdentity(
            server_id="alias-2",
            base_key="alias-2",
            canonical_server_id="canonical-a",
            identity_class="url",
            identity_key="https://alias-2.example",
            rule="normalized_url",
        )
    )
    session.add(
        ServerIdentity(
            server_id="alias-3",
            base_key="alias-3",
            canonical_server_id="canonical-a",
            identity_class="package",
            identity_key="@example/canonical-a",
            rule="package_name",
        )
    )
    session.add(
        ServerIdentity(
            server_id="alias-4",
            base_key="alias-4",
            canonical_server_id="canonical-b",
            identity_class="hostname",
            identity_key="alias-4.example",
            rule="exact_hostname",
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
    response = client.get("/api/identity/canonical-fanout")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["canonical_groups"] == 2, body
    assert body["servers"] == 4, body
    assert body["max_fanout"] == 3, body
    assert body["groups"][0]["member_count"] == 3, body
    assert len(body["groups"][0]["identity_classes"]) == 3, body
    assert len(body["groups"][0]["rules"]) == 3, body
    assert body["class_mix"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)