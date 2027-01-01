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
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, CadenceJobRun

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    started = datetime(2025, 1, 1, 12, 0, 0)
    s = TestingSession()
    s.add(
        CadenceJobRun(
            id=1,
            job="nightly-audit",
            status="success",
            started_at=started,
            finished_at=started + timedelta(seconds=30),
            rows_affected=10,
        )
    )
    s.add(
        CadenceJobRun(
            id=2,
            job="stream-indexer",
            status="running",
            started_at=started + timedelta(minutes=1),
            finished_at=None,
            rows_affected=0,
        )
    )
    s.add(
        CadenceJobRun(
            id=3,
            job="daily-rollup",
            status="failed",
            started_at=started + timedelta(minutes=2),
            finished_at=started + timedelta(minutes=2, seconds=5),
            rows_affected=3,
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
    response = client.get("/api/cadence/jobs/duration")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["count"] == 3, body
    jobs = {item["job"]: item for item in body["jobs"]}
    assert set(jobs) == {"nightly-audit", "stream-indexer", "daily-rollup"}, body
    assert jobs["nightly-audit"]["duration_seconds"] is not None, body
    assert jobs["stream-indexer"]["duration_seconds"] is None, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)