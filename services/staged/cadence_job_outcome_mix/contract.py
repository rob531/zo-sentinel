"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
overrides the real DB dependency, seeds test data and asserts that the
endpoint `/api/cadence/jobs/outcomes` returns a valid response.

Exit code 0 prints "PASS", any exception prints "FAIL" and exits 1.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta

def run() -> bool:
    """Boot the FastAPI app with an in‑memory SQLite DB and run acceptance tests."""
    # FastAPI / testing imports
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy imports for the in‑memory DB
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real app data layer (must be used, not a stub)
    from app.db import get_session
    from app.models import Base, CadenceJobRun

    # Router for this service
    from .router import router

    # ------------------------------------------------------------------
    # 1️⃣ Create an in‑memory SQLite engine and initialise the schema
    # ------------------------------------------------------------------
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    # Session factory bound to the in‑memory engine
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------
    # 2️⃣ Seed test data (3 rows, 2 jobs, 2 statuses)
    # ------------------------------------------------------------------
    now = datetime.utcnow()
    rows = [
        CadenceJobRun(
            id=1,
            job="jobA",
            status="SUCCESS",
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=1, minutes=30),
            rows_affected=10,
            detail="run 1",
        ),
        CadenceJobRun(
            id=2,
            job="jobA",
            status="FAIL",
            started_at=now - timedelta(hours=1, minutes=20),
            finished_at=now - timedelta(hours=1, minutes=10),
            rows_affected=5,
            detail="run 2",
        ),
        CadenceJobRun(
            id=3,
            job="jobB",
            status="SUCCESS",
            started_at=now - timedelta(hours=3),
            finished_at=now - timedelta(hours=2, minutes=45),
            rows_affected=7,
            detail="run 3",
        ),
    ]

    sess = TestingSession()
    sess.add_all(rows)
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------
    # 3️⃣ Dependency override so the app uses the in‑memory session
    # ------------------------------------------------------------------
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------
    # 4️⃣ Run the test client against the endpoint
    # ------------------------------------------------------------------
    client = TestClient(app)
    response = client.get("/api/cadence/jobs/outcomes?days=1")
    assert response.status_code == 200, f"Unexpected status: {response.status_code} {response.text}"
    body = response.json()

    # Basic shape checks
    assert "days" in body, "Response missing 'days'"
    assert body["days"] == 1, f"Expected days=1, got {body.get('days')}"
    assert "jobs" in body and isinstance(body["jobs"], list), "Response missing 'jobs' list"

    # Known job appears
    job_names = {job["job"] for job in body["jobs"]}
    assert "jobA" in job_names, "jobA not present in response"

    # Sum of rows_affected matches seeded total (10+5+7 = 22)
    total_rows = sum(job.get("rows_affected", 0) for job in body["jobs"])
    assert total_rows == 22, f"Expected total rows_affected 22, got {total_rows}"

    # Status counts contain seeded statuses
    status_keys = {status for job in body["jobs"] for status in job.get("status_counts", {})}
    assert "SUCCESS" in status_keys, "SUCCESS status missing in counts"
    assert "FAIL" in status_keys, "FAIL status missing in counts"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)