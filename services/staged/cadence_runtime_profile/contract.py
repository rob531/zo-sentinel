"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite database.
If the service boots, mounts, serves 200 and returns a schema‑valid body the
test prints ``PASS`` and exits 0, otherwise it prints ``FAIL`` and exits 1.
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

    # ------------------------------------------------------------------ #
    # In‑memory SQLite setup (StaticPool makes the same connection reusable)
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------ #
    # Seed data – timestamps are relative to ``now`` so the default window
    # (e.g. days=7) always includes them.
    # ------------------------------------------------------------------ #
    now = datetime.utcnow()
    sess = TestingSession()
    # scanner – three runs, one failed
    sess.add(
        CadenceJobRun(
            job="scanner",
            status="success",
            started_at=now - timedelta(hours=5),
            finished_at=now - timedelta(hours=4, minutes=55),
            rows_affected=10,
            detail="run 1",
        )
    )
    sess.add(
        CadenceJobRun(
            job="scanner",
            status="failed",
            started_at=now - timedelta(hours=4),
            finished_at=now - timedelta(hours=3, minutes=58),
            rows_affected=0,
            detail="run 2",
        )
    )
    sess.add(
        CadenceJobRun(
            job="scanner",
            status="success",
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=1, minutes=50),
            rows_affected=12,
            detail="run 3",
        )
    )
    # enricher – two runs, both success
    sess.add(
        CadenceJobRun(
            job="enricher",
            status="success",
            started_at=now - timedelta(hours=1),
            finished_at=now - timedelta(minutes=45),
            rows_affected=5,
            detail="run 1",
        )
    )
    sess.add(
        CadenceJobRun(
            job="enricher",
            status="success",
            started_at=now - timedelta(minutes=30),
            finished_at=now - timedelta(minutes=20),
            rows_affected=7,
            detail="run 2",
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override – each request gets a fresh session bound to the
    # in‑memory engine.
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build FastAPI app with the router and the overridden dependency.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------ #
    # Execute the acceptance test.
    # ------------------------------------------------------------------ #
    client = TestClient(app)
    response = client.get("/api/cadence/runtime?days=7")
    assert response.status_code == 200, response.text
    body = response.json()

    # Basic shape checks
    assert body.get("days") == 7, body
    jobs = body.get("jobs")
    assert isinstance(jobs, list), body
    assert len(jobs) == 2, body  # scanner + enricher

    # Helper to locate a job entry
    def find(job_name: str):
        for j in jobs:
            if j.get("job") == job_name:
                return j
        raise AssertionError(f"{job_name!r} not found in response")

    scanner = find("scanner")
    assert scanner.get("runs") == 3, scanner
    assert scanner.get("failed") == 1, scanner
    seconds = scanner.get("seconds", {})
    assert seconds.get("max") >= seconds.get("min"), seconds

    enricher = find("enricher")
    assert enricher.get("runs") == 2, enricher

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)