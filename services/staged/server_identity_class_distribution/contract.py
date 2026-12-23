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

Run:  python -m services.staged.server_identity_class_distribution.contract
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
    from app.models import Base, ServerIdentity

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        ServerIdentity(
            server_id="srv1",
            base_key="base1",
            canonical_server_id="c1",
            identity_class="primary",
            identity_key="identity1",
            rule="rule-a",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv2",
            base_key="base2",
            canonical_server_id="c1",
            identity_class="primary",
            identity_key="identity2",
            rule="rule-a",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv3",
            base_key="base3",
            canonical_server_id="c2",
            identity_class="secondary",
            identity_key="identity3",
            rule="rule-b",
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
    response = client.get("/api/identity/class-distribution")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 3, body
    assert body["distinct_canonical_ids"] == 2, body
    assert body["alias_ratio"] > 0, body
    assert len(body["by_identity_class"]) >= 1, body
    assert body["largest_clusters"][0]["canonical_server_id"] == "c1", body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)