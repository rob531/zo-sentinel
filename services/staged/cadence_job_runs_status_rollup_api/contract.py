"""Acceptance self-test for the cadence job status rollup API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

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

    session = TestingSession()
    try:
        session.add_all(
            [
                CadenceJobRun(
                    job="scan",
                    status="ok",
                    started_at=datetime(2025, 1, 1, 10, 0, 0),
                    finished_at=datetime(2025, 1, 1, 10, 1, 0),
                    rows_affected=2,
                ),
                CadenceJobRun(
                    job="scan",
                    status="ok",
                    started_at=datetime(2025, 1, 1, 11, 0, 0),
                    finished_at=datetime(2025, 1, 1, 11, 1, 0),
                    rows_affected=None,
                ),
                CadenceJobRun(
                    job="scan",
                    status="failed",
                    started_at=datetime(2025, 1, 1, 12, 0, 0),
                    finished_at=datetime(2025, 1, 1, 12, 1, 0),
                    rows_affected=1,
                ),
                CadenceJobRun(
                    job="ingest",
                    status="ok",
                    started_at=datetime(2025, 1, 1, 13, 0, 0),
                    finished_at=datetime(2025, 1, 1, 13, 1, 0),
                    rows_affected=4,
                ),
            ]
        )
        session.commit()
    finally:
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

    client = TestClient(app)
    response = client.get("/api/cadence/jobs/status-rollup")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == {"jobs"}, body
    jobs = body["jobs"]
    assert isinstance(jobs, list), body
    assert len({row["job"] for row in jobs}) == 2, jobs

    expected_keys = {
        "job",
        "status",
        "run_count",
        "rows_affected_sum",
        "last_started_at",
        "last_finished_at",
    }
    assert all(set(row) == expected_keys for row in jobs), jobs

    scan_ok = next(
        row for row in jobs if row["job"] == "scan" and row["status"] == "ok"
    )
    assert scan_ok["run_count"] == 2, scan_ok
    assert scan_ok["rows_affected_sum"] == 2, scan_ok

    assert jobs == sorted(jobs, key=lambda row: (row["job"], row["status"])), jobs
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)