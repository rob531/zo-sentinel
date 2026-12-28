"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.server_identity_class_profile.contract` -- and a zero
exit is the proof that the service boots, mounts, serves 200, and returns a
schema-valid body over the REAL data layer (overridden to an in-memory SQLite
for hermeticity). A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1),
not a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.server_identity_class_profile.contract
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        ServerIdentity(
            server_id="srv-alpha-1",
            base_key="alpha",
            identity_key="alpha-key-1",
            identity_class="alpha",
            canonical_server_id="canonical-alpha",
            rule="rule-a",
        )
    )
    s.add(
        ServerIdentity(
            server_id="srv-alpha-2",
            base_key="alpha",
            identity_key="alpha-key-2",
            identity_class="alpha",
            canonical_server_id="canonical-alpha-2",
            rule="rule-a",
        )
    )
    s.add(
        ServerIdentity(
            server_id="srv-beta-1",
            base_key="beta",
            identity_key="beta-key-1",
            identity_class="beta",
            canonical_server_id="canonical-beta",
            rule="rule-b",
        )
    )
    s.add(
        ServerIdentity(
            server_id="srv-gamma-1",
            base_key="gamma",
            identity_key="gamma-key-1",
            identity_class="gamma",
            canonical_server_id="canonical-gamma",
            rule="rule-a",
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
    r = c.get("/api/identity/class-profile")
    assert r.status_code == 200, r.text
    body = r.json()

    assert len(body["classes"]) == 3, body
    alpha = next(item for item in body["classes"] if item["identity_class"] == "alpha")
    assert alpha["servers"] == 2, body
    assert body["totals"]["servers"] == 4, body
    assert len(body["rules"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)