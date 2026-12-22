"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body
over the REAL data layer (overridden to an in-memory SQLite for hermeticity).
A non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.vuln_link_confidence_matrix.contract
      ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys

ENDPOINT_CANDIDATES = (
    "/api/vuln/links/confidence-matrix",
    "/vuln/links/confidence-matrix",
    "/api/api/vuln/links/confidence-matrix",
)


def _get(client):
    last = None
    for url in ENDPOINT_CANDIDATES:
        r = client.get(url)
        if r.status_code == 200:
            return r
        last = r
    return last


def _bucket(buckets: dict, name: str):
    for key, value in buckets.items():
        if str(key).strip().lower() == name:
            return value
    return None


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, VulnAdvisory, VulnLink

    from .router import router

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(VulnAdvisory(
        id=1,
        feed="osv",
        source_url="https://example.invalid/advisory/1",
        severity="HIGH",
        ecosystem="npm",
        package="lodash",
    ))
    s.add(VulnLink(
        id=1,
        advisory_id=1,
        server_id="srv1",
        match_basis="package",
        match_value="lodash",
        match_confidence=0.95,
    ))
    s.add(VulnLink(
        id=2,
        advisory_id=1,
        server_id="srv2",
        match_basis="host",
        match_value="host.example.invalid",
        match_confidence=0.6,
    ))
    s.add(VulnLink(
        id=3,
        advisory_id=1,
        server_id="srv3",
        match_basis="repo",
        match_value="acme/repo",
        match_confidence=0.2,
    ))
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
    r = _get(c)
    assert r is not None and r.status_code == 200, getattr(r, "text", "no response")
    body = r.json()
    assert body["total_links"] == 3, body

    buckets = body["confidence_buckets"]
    assert isinstance(buckets, dict), body
    assert _bucket(buckets, "high") == 1, body
    assert _bucket(buckets, "medium") == 1, body
    assert _bucket(buckets, "low") == 1, body
    assert _bucket(buckets, "high") is not None, body
    assert _bucket(buckets, "medium") is not None, body
    assert _bucket(buckets, "low") is not None, body

    basis = body["basis_counts"]
    assert isinstance(basis, dict), body
    assert basis.get("package") == 1, body
    assert basis.get("host") == 1, body
    assert basis.get("repo") == 1, body

    rows = body["rows"]
    assert isinstance(rows, list) and len(rows) == 3, body
    for row in rows:
        assert row["server_count"] == 1, body
        assert row["link_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)