"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.cadence_rows_affected_drift_api.contract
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
    from app.models import Base, CadenceJobRun

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    started = datetime(2025, 1, 1, tzinfo=timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="job_a",
                status="success",
                started_at=started,
                finished_at=started + timedelta(seconds=1),
                rows_affected=100,
                detail="ok",
            ),
            CadenceJobRun(
                id=2,
                job="job_a",
                status="success",
                started_at=started + timedelta(minutes=1),
                finished_at=started + timedelta(minutes=1, seconds=1),
                rows_affected=110,
                detail="ok",
            ),
            CadenceJobRun(
                id=3,
                job="job_a",
                status="success",
                started_at=started + timedelta(minutes=2),
                finished_at=started + timedelta(minutes=2, seconds=1),
                rows_affected=120,
                detail="ok",
            ),
            CadenceJobRun(
                id=4,
                job="job_a",
                status="success",
                started_at=started + timedelta(minutes=3),
                finished_at=started + timedelta(minutes=3, seconds=1),
                rows_affected=0,
                detail="no rows",
            ),
            CadenceJobRun(
                id=5,
                job="job_b",
                status="error",
                started_at=started + timedelta(minutes=4),
                finished_at=started + timedelta(minutes=4, seconds=1),
                rows_affected=0,
                detail="failed",
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/cadence/rows-affected-drift")
        assert response.status_code == 200, response.text
        body = response.json()

    jobs = {item["job"]: item for item in body["jobs"]}
    assert jobs["job_a"]["run_count"] == 4, body
    assert jobs["job_a"]["zero_row_streak"] == 1, body
    assert "job_b" in body["stalled_jobs"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)