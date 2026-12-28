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

Run:  python -m services.staged.vuln_links_match_basis_api.contract   ->  prints PASS / FAIL, exits 0/1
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
            id=1,
            advisory_id="adv-1",
            server_id="srv-1",
            match_basis="CVE",
            match_value="CVE-2024-0001",
            match_confidence=0.9,
        )
    )
    s.add(
        VulnLink(
            id=2,
            advisory_id="adv-2",
            server_id="srv-2",
            match_basis="CVE",
            match_value="CVE-2024-0002",
            match_confidence=0.4,
        )
    )
    s.add(
        VulnLink(
            id=3,
            advisory_id="adv-3",
            server_id="srv-3",
            match_basis="PACKAGE",
            match_value="example-package",
            match_confidence=0.8,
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
    r = c.get("/api/vuln-links/match-basis")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_links"] == 3, body

    bases = {item["match_basis"]: item for item in body["bases"]}
    assert bases["CVE"]["link_count"] == 2, body
    assert bases["CVE"]["low_confidence_links"] == 1, body
    assert bases["PACKAGE"]["link_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)