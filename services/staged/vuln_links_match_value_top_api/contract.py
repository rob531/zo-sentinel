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

Run:  python -m services.staged.vuln_links_match_value_top_api.contract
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
    from app.models import Base, VulnLink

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
        VulnLink(
            advisory_id="adv-1",
            server_id="server-1",
            match_basis="package",
            match_value="lodash",
            match_confidence=1.0,
        )
    )
    s.add(
        VulnLink(
            advisory_id="adv-2",
            server_id="server-2",
            match_basis="package",
            match_value="lodash",
            match_confidence=1.0,
        )
    )
    s.add(
        VulnLink(
            advisory_id="adv-3",
            server_id="server-3",
            match_basis="package",
            match_value="lodash",
            match_confidence=1.0,
        )
    )
    s.add(
        VulnLink(
            advisory_id="adv-4",
            server_id="server-4",
            match_basis="package",
            match_value="requests",
            match_confidence=1.0,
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
    r = c.get("/api/vuln-links/top-match-values")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 4, body
    assert body["values"], body
    assert body["values"][0]["links"] == 3, body
    assert body["distinct_values"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)