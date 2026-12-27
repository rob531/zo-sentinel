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

Run:  python -m services.staged.server_identity_base_key_collision_api.contract
    ->  prints PASS / FAIL, exits 0/1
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

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(ServerIdentity(server_id="srv1", base_key="k1", identity_key="ik1",
                         identity_class="CLASS_A",
                         canonical_server_id="canon-1", rule="rule-1"))
    s.add(ServerIdentity(server_id="srv2", base_key="k1", identity_key="ik2",
                         identity_class="CLASS_B",
                         canonical_server_id="canon-2", rule="rule-1"))
    s.add(ServerIdentity(server_id="srv3", base_key="k2", identity_key="ik3",
                         identity_class="CLASS_A",
                         canonical_server_id="canon-3", rule="rule-2"))
    s.add(ServerIdentity(server_id="srv4", base_key="k3", identity_key="ik4",
                         identity_class="CLASS_C",
                         canonical_server_id="canon-4", rule="rule-3"))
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
    r = c.get("/api/identity/base-key-collisions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 4, body
    assert body["collision_count"] == 1, body

    collisions = body["collisions"]
    assert len(collisions) == 1, body
    entry = collisions[0]
    assert entry["base_key"] == "k1", body
    assert entry["servers"] == 2, body
    assert sorted(entry["identity_classes"]) == ["CLASS_A", "CLASS_B"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)