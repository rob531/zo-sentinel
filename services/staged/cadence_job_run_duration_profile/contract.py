"""contract.py -- the service's ACCEPTANCE self‑test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB.
If the service boots, mounts the router, serves 200 and returns a
schema‑valid body, the script prints ``PASS`` and exits 0.
Otherwise it prints ``FAIL`` and exits 1.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    """Execute the self‑test.

    Returns ``True`` on success; any exception bubbles up to ``__main__``.
    """
    # FastAPI & test utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Application data layer
    from app.db import get_session
    from app.models import Base, CadenceJobRun

    # Service router
    from .router import router

    # ------------------------------------------------------------------ #
    # Build an in‑memory SQLite DB that mimics the real Postgres schema.
    # ------------------------------------------------------------------ #
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # --------------------------------------------------------------- #
    # Seed the DB with deterministic data for the acceptance test.
    # --------------------------------------------------------------- #
    sess = TestingSession()

    # Helper to build timestamps
    now = datetime.utcnow()
    def ts(offset_minutes: int) -> datetime:
        return now + timedelta(minutes=offset_minutes)

    # Job A – 4 runs (3 with finished_at, 1 NULL finished_at, 1 failure)
    sess.add(
        CadenceJobRun(
            id=1,
            job="jobA",
            status="ok",
            started_at=ts(0),
            finished_at=ts(10),          # 600 s
            rows_affected=0,
            detail=None,
        )
    )
    sess.add(
        CadenceJobRun(
            id=2,
            job="jobA",
            status="ok",
            started_at=ts(20),
            finished_at=ts(40),          # 1200 s
            rows_affected=0,
            detail=None,
        )
    )
    sess.add(
        CadenceJobRun(
            id=3,
            job="jobA",
            status="ok",
            started_at=ts(50),
            finished_at=ts(80),          # 1800 s
            rows_affected=0,
            detail=None,
        )
    )
    sess.add(
        CadenceJobRun(
            id=4,
            job="jobA",
            status="error",               # failure
            started_at=ts(90),
            finished_at=ts(110),          # 1200 s (included in stats)
            rows_affected=0,
            detail=None,
        )
    )
    sess.add(
        CadenceJobRun(
            id=5,
            job="jobA",
            status="ok",
            started_at=ts(120),
            finished_at=None,             # NULL finished_at → excluded from stats
            rows_affected=0,
            detail=None,
        )
    )

    # Job B – 2 successful runs
    sess.add(
        CadenceJobRun(
            id=6,
            job="jobB",
            status="ok",
            started_at=ts(0),
            finished_at=ts(5),            # 300 s
            rows_affected=0,
            detail=None,
        )
    )
    sess.add(
        CadenceJobRun(
            id=7,
            job="jobB",
            status="ok",
            started_at=ts(10),
            finished_at=ts(16),           # 360 s
            rows_affected=0,
            detail=None,
        )
    )

    # Job C – single run
    sess.add(
        CadenceJobRun(
            id=8,
            job="jobC",
            status="ok",
            started_at=ts(0),
            finished_at=ts(8),            # 480 s
            rows_affected=0,
            detail=None,
        )
    )

    sess.commit()
    sess.close()

    # ------------------------------------------------------------------ #
    # Dependency override so the service uses the in‑memory DB.
    # ------------------------------------------------------------------ #
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------ #
    # Build the FastAPI app, mount the router, and run the test client.
    # ------------------------------------------------------------------ #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/cadence/jobs/duration-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    jobs = body.get("jobs")
    assert isinstance(jobs, list), body
    assert len(jobs) == 3, f"expected 3 jobs, got {len(jobs)}"

    # Find the entry for jobA and validate its statistics.
    job_a = next((j for j in jobs if j.get("job") == "jobA"), None)
    assert job_a is not None, "jobA missing from response"
    # Median of [600, 1200, 1800, 1200] -> sorted [600,1200,1200,1800] median = (1200+1200)/2 = 1200
    # The implementation uses statistics.median which yields 1200 for even count.
    assert job_a.get("median_seconds") == 1200, f"unexpected median {job_a.get('median_seconds')}"
    # Ensure the NULL‑finished_at row is counted in runs but not in duration stats.
    assert job_a.get("runs") == 5, f"unexpected runs count {job_a.get('runs')}"
    assert job_a.get("failures") == 1, f"unexpected failures count {job_a.get('failures')}"
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)