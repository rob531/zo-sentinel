from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CadenceJobRun


_CANONICAL_STATUSES = ("ok", "failed", "error", "success")
_SUCCESS_STATUSES = {"ok", "success"}
_FAILURE_STATUSES = {"failed", "error"}


def summarize_job_status_profile(db: Session) -> Dict[str, object]:
    """Summarise cadence job runs using the real application model."""
    rows = db.execute(select(CadenceJobRun)).scalars().all()

    grouped: Dict[str, List[CadenceJobRun]] = {}
    for row in rows:
        grouped.setdefault(row.job, []).append(row)

    jobs: List[Dict[str, object]] = []
    total_runs = 0
    total_failed_runs = 0

    for job_name in sorted(grouped):
        job_rows = grouped[job_name]
        by_status = {status: 0 for status in _CANONICAL_STATUSES}
        durations: List[float] = []
        rows_affected = 0

        for row in job_rows:
            status = row.status
            if status in by_status:
                by_status[status] += 1
            else:
                by_status[status] = 1

            if row.rows_affected is not None:
                rows_affected += int(row.rows_affected)

            started_at = row.started_at
            finished_at = row.finished_at
            if started_at is not None and finished_at is not None:
                duration = (finished_at - started_at).total_seconds()
                durations.append(float(duration))

        run_count = len(job_rows)
        successful_runs = sum(
            count for status, count in by_status.items()
            if status in _SUCCESS_STATUSES
        )
        failed_runs = sum(
            count for status, count in by_status.items()
            if status in _FAILURE_STATUSES
        )

        total_runs += run_count
        total_failed_runs += failed_runs

        jobs.append(
            {
                "job": job_name,
                "runs": run_count,
                "by_status": by_status,
                "success_rate": float(successful_runs / run_count) if run_count else 0.0,
                "rows_affected": int(rows_affected),
                "mean_duration_s": float(sum(durations) / len(durations)) if durations else 0.0,
                "median_duration_s": float(median(durations)) if durations else 0.0,
                "failed_runs": int(failed_runs),
            }
        )

    return {
        "totals": {
            "jobs": len(grouped),
            "runs": total_runs,
            "failed_runs": total_failed_runs,
        },
        "jobs": jobs,
    }


def get_job_status_profile(db: Session) -> Dict[str, object]:
    return summarize_job_status_profile(db)


def job_status_profile(db: Session) -> Dict[str, object]:
    return summarize_job_status_profile(db)


def build_job_status_profile(db: Session) -> Dict[str, object]:
    return summarize_job_status_profile(db)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/cadence/job-status-profile")
    def read_job_status_profile(db: Session = Depends(get_session)):
        return summarize_job_status_profile(db)

    start = datetime(2024, 1, 1, 12, 0, 0)
    end = start + timedelta(seconds=10)

    with TestSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    job="alpha",
                    status="ok",
                    started_at=start,
                    finished_at=end,
                    rows_affected=3,
                    detail="ok run",
                ),
                CadenceJobRun(
                    job="alpha",
                    status="failed",
                    started_at=start,
                    finished_at=end,
                    rows_affected=0,
                    detail="failed run",
                ),
                CadenceJobRun(
                    job="beta",
                    status="success",
                    started_at=start,
                    finished_at=end,
                    rows_affected=5,
                    detail="successful run",
                ),
                CadenceJobRun(
                    job="beta",
                    status="success",
                    started_at=start,
                    finished_at=end,
                    rows_affected=7,
                    detail="successful run",
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/cadence/job-status-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"]["jobs"] == 2
    assert payload["totals"]["runs"] == 4
    assert payload["totals"]["failed_runs"] == 1

    failing_job = next(job for job in payload["jobs"] if job["by_status"].get("failed") == 1)
    assert failing_job["success_rate"] == 0.5
    assert failing_job["mean_duration_s"] == 10.0
    assert failing_job["median_duration_s"] == 10.0
    assert failing_job["failed_runs"] == 1

    print("PASS")