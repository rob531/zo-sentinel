from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _duration_seconds(db: Session):
    """Return a SQL expression for elapsed seconds."""
    if db.get_bind().dialect.name == "postgresql":
        return func.extract(
            "epoch",
            CadenceJobRun.finished_at - CadenceJobRun.started_at,
        )
    return (
        func.julianday(CadenceJobRun.finished_at)
        - func.julianday(CadenceJobRun.started_at)
    ) * 86400.0


def job_run_status_distribution(db: Session) -> Dict[str, object]:
    """Summarize cadence job runs by job, status, duration, and affected rows."""
    duration_seconds = _duration_seconds(db)
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            func.count(CadenceJobRun.id).label("run_count"),
            func.count(CadenceJobRun.finished_at).label("timed_count"),
            func.avg(duration_seconds).label("avg_seconds"),
            func.coalesce(func.sum(CadenceJobRun.rows_affected), 0).label(
                "rows_affected"
            ),
        )
        .group_by(CadenceJobRun.job, CadenceJobRun.status)
    ).all()

    grouped: Dict[str, Dict[str, object]] = {}
    for job, status, run_count, timed_count, avg_seconds, rows_affected in rows:
        entry = grouped.setdefault(
            job,
            {
                "job": job,
                "statuses": {},
                "runs": 0,
                "avg_seconds": 0.0,
                "rows_affected": 0,
            },
        )
        entry["statuses"][status] = int(run_count)
        entry["runs"] = int(entry["runs"]) + int(run_count)
        entry["rows_affected"] = int(entry["rows_affected"]) + int(rows_affected or 0)
        entry["_timed_count"] = int(entry.get("_timed_count", 0)) + int(timed_count or 0)
        entry["_duration_total"] = float(entry.get("_duration_total", 0.0)) + (
            float(avg_seconds or 0.0) * int(timed_count or 0)
        )

    jobs: List[Dict[str, object]] = []
    for job in sorted(grouped):
        entry = grouped[job]
        timed_count = int(entry.pop("_timed_count", 0))
        duration_total = float(entry.pop("_duration_total", 0.0))
        entry["avg_seconds"] = (
            float(duration_total / timed_count) if timed_count else 0.0
        )
        entry["statuses"] = dict(sorted(entry["statuses"].items()))
        jobs.append(entry)

    return {
        "jobs": jobs,
        "total_runs": sum(int(job["runs"]) for job in jobs),
    }


get_job_run_status_distribution = job_run_status_distribution
compute_job_run_status_distribution = job_run_status_distribution


if __name__ == "__main__":
    from datetime import datetime, timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    CadenceJobRun.__table__.create(test_engine)

    base = datetime(2024, 1, 1, 12, 0, 0)
    with TestingSession() as db:
        db.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="alpha",
                    status="succeeded",
                    started_at=base,
                    finished_at=base + timedelta(seconds=2),
                    rows_affected=10,
                    detail="seed",
                ),
                CadenceJobRun(
                    id=2,
                    job="alpha",
                    status="failed",
                    started_at=base,
                    finished_at=base + timedelta(seconds=4),
                    rows_affected=5,
                    detail="seed",
                ),
                CadenceJobRun(
                    id=3,
                    job="beta",
                    status="succeeded",
                    started_at=base,
                    finished_at=base + timedelta(seconds=6),
                    rows_affected=20,
                    detail="seed",
                ),
                CadenceJobRun(
                    id=4,
                    job="beta",
                    status="failed",
                    started_at=base,
                    finished_at=base + timedelta(seconds=8),
                    rows_affected=15,
                    detail="seed",
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/cadence/job-run-status-distribution")
    def distribution(db: Session = Depends(get_session)):
        return job_run_status_distribution(db)

    def override_get_session():
        with TestingSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/cadence/job-run-status-distribution"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2
    assert payload["total_runs"] == 4
    assert sum(
        count
        for job in payload["jobs"]
        for count in job["statuses"].values()
    ) == 4
    assert all(
        isinstance(job["avg_seconds"], float) and job["avg_seconds"] >= 0
        for job in payload["jobs"]
    )
    print("PASS")