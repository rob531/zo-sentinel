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

Run:  python -m services.staged.perspective_snapshot_size_trend.contract
"""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, Perspective, PerspectiveSnapshot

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
        Perspective(
            id="perspective-a",
            org_id="org-1",
            name="Perspective A",
            description="First perspective",
            facet_filters="{}",
            created_by="test-user",
        )
    )
    s.add(
        Perspective(
            id="perspective-b",
            org_id="org-1",
            name="Perspective B",
            description="Second perspective",
            facet_filters="{}",
            created_by="test-user",
        )
    )
    s.add(
        PerspectiveSnapshot(
            id=1,
            perspective_id="perspective-a",
            taken_at=datetime(2024, 1, 1, 12, 0, 0),
            membership='["one", "two"]',
        )
    )
    s.add(
        PerspectiveSnapshot(
            id=2,
            perspective_id="perspective-a",
            taken_at=datetime(2024, 1, 2, 12, 0, 0),
            membership='["one", "two", "three", "four", "five"]',
        )
    )
    s.add(
        PerspectiveSnapshot(
            id=3,
            perspective_id="perspective-b",
            taken_at=datetime(2024, 1, 1, 12, 0, 0),
            membership='["only"]',
        )
    )
    s.add(
        PerspectiveSnapshot(
            id=4,
            perspective_id="perspective-b",
            taken_at=datetime(2024, 1, 1, 12, 0, 0),
            membership='["only"]',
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
    r = c.get("/api/perspectives/snapshot-size-trend")
    assert r.status_code == 200, r.text
    body = r.json()
    perspectives = body["perspectives"]
    by_id = {item["perspective_id"]: item for item in perspectives}

    a = by_id["perspective-a"]
    assert a["snapshot_count"] == 2, body
    assert a["membership_first"] == 2, body
    assert a["membership_last"] == 5, body
    assert a["delta"] == 3, body

    b = by_id["perspective-b"]
    assert b["delta"] == 0, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)