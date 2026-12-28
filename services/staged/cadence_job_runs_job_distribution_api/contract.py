from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = testing_session()
    session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="daily-report",
                status="OK",
                started_at=now - timedelta(hours=3),
                finished_at=now - timedelta(hours=3, minutes=-59),
                rows_affected=10,
            ),
            CadenceJobRun(
                id=2,
                job="daily-report",
                status="success",
                started_at=now - timedelta(hours=2),
                finished_at=now - timedelta(hours=2, minutes=-59),
                rows_affected=12,
            ),
            CadenceJobRun(
                id=3,
                job="daily-report",
                status="FAILED",
                started_at=now - timedelta(hours=1),
                finished_at=now - timedelta(hours=1, minutes=-59),
                rows_affected=0,
            ),
            CadenceJobRun(
                id=4,
                job="weekly-sync",
                status="skipped",
                started_at=now - timedelta(hours=4),
                finished_at=now - timedelta(hours=4, minutes=-59),
                rows_affected=0,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/cadence/jobs/distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert len(body["jobs"]) == 2, body

    failing_job = next(job for job in body["jobs"] if job["failed_runs"] == 1)
    assert failing_job["failure_rate_pct"] > 0, body
    assert failing_job["ok_runs"] == 2, body

    for job in body["jobs"]:
        assert (
            job["ok_runs"] + job["failed_runs"] + job["other_status_runs"]
            == job["runs"]
        ), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)