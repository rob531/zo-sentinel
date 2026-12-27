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

Run:  python -m services._exemplar.contract   ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, FreshnessStat

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        FreshnessStat(
            surface="fresh_surface_one",
            payload={"value": 1},
            computed_at=now - timedelta(hours=1),
            compute_seconds=1.5,
        )
    )
    s.add(
        FreshnessStat(
            surface="fresh_surface_two",
            payload={"value": 2},
            computed_at=now - timedelta(hours=2),
            compute_seconds=2.5,
        )
    )
    s.add(
        FreshnessStat(
            surface="stale_surface",
            payload={"value": 3},
            computed_at=now - timedelta(hours=72),
            compute_seconds=3.5,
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
    r = c.get("/api/freshness/computed-at-lag")
    assert r.status_code == 200, r.text
    body = r.json()

    assert body["max_age_hours"] == 24, body
    assert body["total_surfaces"] == 3, body
    assert body["stale_count"] == 1, body
    assert body["fresh_count"] == 2, body
    assert body["stale_surfaces"][0]["surface"] == "stale_surface", body
    assert body["stale_surfaces"][0]["age_hours"] >= 72, body
    assert body["stale_surfaces"][0]["compute_seconds"] == 3.5, body
    assert body["compute_seconds"]["min"] == 1.5, body
    assert body["compute_seconds"]["median"] == 2.5, body
    assert body["compute_seconds"]["max"] == 3.5, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)