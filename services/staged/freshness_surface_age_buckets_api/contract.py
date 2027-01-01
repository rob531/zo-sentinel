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

Run:  python -m services._exemplar.contract   ->   prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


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

    now = datetime.utcnow()
    s = TestingSession()
    s.add(
        FreshnessStat(
            surface="fresh-surface",
            payload={"age": "10m"},
            computed_at=now - timedelta(minutes=10),
            compute_seconds=1.0,
        )
    )
    s.add(
        FreshnessStat(
            surface="three-hour-surface",
            payload={"age": "3h"},
            computed_at=now - timedelta(hours=3),
            compute_seconds=2.0,
        )
    )
    s.add(
        FreshnessStat(
            surface="two-day-surface",
            payload={"age": "2d"},
            computed_at=now - timedelta(days=2),
            compute_seconds=3.0,
        )
    )
    s.add(
        FreshnessStat(
            surface="slowest-surface",
            payload={"age": "30d"},
            computed_at=now - timedelta(days=30),
            compute_seconds=12.5,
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
    r = c.get("/api/freshness/surface-age-buckets")
    assert r.status_code == 200, r.text
    body = r.json()

    expected_buckets = {"0-1h", "1-6h", "6-24h", "1-7d", "over-7d"}
    actual_buckets = {item["bucket"] for item in body["buckets"]}
    assert expected_buckets.issubset(actual_buckets), body
    assert body["slowest"][0]["surface"] == "slowest-surface", body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)