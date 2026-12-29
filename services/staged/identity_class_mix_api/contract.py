"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.identity_class_mix_api.contract` -- and a zero exit is
the proof that the service boots, mounts, serves 200, and returns a schema-valid
body over the REAL data layer (overridden to an in-memory SQLite for
hermeticity). A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.identity_class_mix_api.contract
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
            server_id="identity-1",
            base_key="base-a",
            identity_key="canonical-a",
            identity_class="canonical",
            canonical_server_id="canonical-1",
            rule="canonical",
        )
    )
    s.add(
        ServerIdentity(
            server_id="identity-2",
            base_key="base-a",
            identity_key="canonical-b",
            identity_class="canonical",
            canonical_server_id="canonical-1",
            rule="canonical",
        )
    )
    s.add(
        ServerIdentity(
            server_id="identity-3",
            base_key="base-b",
            identity_key="alias-a",
            identity_class="alias",
            canonical_server_id="canonical-2",
            rule="alias",
        )
    )
    s.add(
        ServerIdentity(
            server_id="identity-4",
            base_key="base-c",
            identity_key="unknown-a",
            identity_class="unknown",
            canonical_server_id="canonical-3",
            rule="unknown",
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
    r = c.get("/api/identity/class-mix")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 4, body

    classes = body["classes"]
    assert any(entry["count"] >= 2 for entry in classes), body
    assert all(entry["canonical_servers"] <= entry["count"] for entry in classes), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)