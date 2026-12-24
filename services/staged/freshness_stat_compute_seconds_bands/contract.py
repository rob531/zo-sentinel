"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services._exemplar.contract   ->  prints PASS / FAIL, exits 0/1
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
    from app.models import Base, FreshnessStat

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    seeded = [
        ("surface-a", 0.1),
        ("surface-b", 0.9),
        ("surface-c", 1.0),
        ("surface-d", 4.9),
        ("surface-e", 5.0),
        ("surface-f", 29.9),
        ("surface-g", 30.0),
        ("surface-h", 119.9),
        ("surface-i", 120.0),
        ("surface-j", 600.0),
        ("surface-k", 7.5),
        ("surface-l", 45.0),
    ]

    s = TestingSession()
    s.add_all(
        FreshnessStat(surface=surface, payload={}, compute_seconds=compute_seconds)
        for surface, compute_seconds in seeded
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
    response = client.get("/api/freshness/compute-seconds-bands")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["bands"] == [
        {"band": "[0,1)", "count": 2},
        {"band": "[1,5)", "count": 2},
        {"band": "[5,30)", "count": 3},
        {"band": "[30,120)", "count": 3},
        {"band": "[120,inf)", "count": 2},
    ], body
    assert body["surfaces"] == 12, body
    assert body["slowest"][0] == {
        "surface": "surface-j",
        "compute_seconds": 600.0,
    }, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)