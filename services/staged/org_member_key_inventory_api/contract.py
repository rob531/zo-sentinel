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

Run:  python -m services.staged.org_member_key_inventory_api.contract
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
    from app.models import ApiKey, Org, User

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(eng)
    User.__table__.create(eng)
    ApiKey.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(Org(id="org-1", name="First Organisation"))
    s.add(Org(id="org-2", name="Second Organisation"))
    s.add(
        User(
            id="user-1",
            email="one@example.test",
            org_id="org-1",
            password_hash="password-hash-1",
            role="member",
        )
    )
    s.add(
        User(
            id="user-2",
            email="two@example.test",
            org_id="org-1",
            password_hash="password-hash-2",
            role="admin",
        )
    )
    s.add(
        ApiKey(
            id="key-1",
            org_id="org-1",
            key_hash="seed-key-hash-must-not-be-exposed",
            label="Primary key",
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

    client = TestClient(app)
    response = client.get("/api/orgs/member-key-inventory")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["totals"]["orgs"] == 2, body
    assert body["totals"]["users"] == 2, body
    assert body["totals"]["api_keys"] == 1, body

    orgs = body["orgs"]
    first_org = next(org for org in orgs if org["org_id"] == "org-1")
    assert first_org["user_count"] == 2, body
    assert first_org["api_key_count"] == 1, body

    keyless_org = next(org for org in orgs if org["org_id"] == "org-2")
    assert keyless_org["user_count"] == 0, body
    assert keyless_org["api_key_count"] == 0, body
    assert keyless_org["orgs_with_no_users"] == 1, body
    assert keyless_org["orgs_with_no_keys"] == 1, body

    assert "seed-key-hash-must-not-be-exposed" not in response.text, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)