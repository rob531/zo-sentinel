"""Logic for the cadence job status mix service."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _naive_utc(value: datetime | date | str | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime.combine(value, datetime.min.time())
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _duration_seconds(started_at: Any, finished_at: Any) -> float | None:
    started = _naive_utc(started_at)
    finished = _naive_utc(finished_at)
    if started is None or finished is None:
        return None
    return (finished - started).total_seconds()


def job_status_mix(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return job/status counts and averages for runs in the recent period."""
    if days < 1:
        days = 1

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - (
        __import__("datetime").timedelta(days=days)
    )
    runs = db.execute(
        select(CadenceJobRun).where(CadenceJobRun.started_at >= cutoff)
    ).scalars().all()

    grouped: Dict[tuple[str, str], List[CadenceJobRun]] = {}
    jobs: set[str] = set()
    statuses: set[str] = set()

    for run in runs:
        job = run.job or "unknown"
        status = run.status or "unknown"
        grouped.setdefault((job, status), []).append(run)
        jobs.add(job)
        statuses.add(status)

    job_rows: List[Dict[str, Any]] = []
    for (job, status), group in sorted(grouped.items()):
        rows_affected = [
            float(run.rows_affected)
            for run in group
            if run.rows_affected is not None
        ]
        durations = [
            duration
            for run in group
            if (duration := _duration_seconds(run.started_at, run.finished_at))
            is not None
        ]

        job_rows.append(
            {
                "job": job,
                "status": status,
                "count": len(group),
                "avg_rows_affected": (
                    sum(rows_affected) / len(rows_affected) if rows_affected else 0.0
                ),
                "avg_duration_seconds": (
                    sum(durations) / len(durations) if durations else 0.0
                ),
            }
        )

    return {
        "jobs": job_rows,
        "totals": {
            "runs": len(runs),
            "jobs": len(jobs),
            "statuses": len(statuses),
        },
    }


def get_job_status_mix(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for the service router."""
    return job_status_mix(db, days=days)


def compute_job_status_mix(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for the service router."""
    return job_status_mix(db, days=days)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    testing_session = sessionmaker(bind=engine)()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    testing_session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="job-a",
                status="success",
                started_at=now,
                finished_at=now.replace(second=10),
                rows_affected=100,
                detail="ok",
            ),
            CadenceJobRun(
                id=2,
                job="job-a",
                status="failure",
                started_at=now,
                finished_at=now.replace(second=20),
                rows_affected=50,
                detail="error",
            ),
            CadenceJobRun(
                id=3,
                job="job-b",
                status="success",
                started_at=now,
                finished_at=now.replace(second=30),
                rows_affected=200,
                detail="ok",
            ),
            CadenceJobRun(
                id=4,
                job="job-b",
                status="failure",
                started_at=now,
                finished_at=now.replace(second=40),
                rows_affected=25,
                detail="error",
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/cadence/job-runs/job-status-mix")
    def job_status_mix_endpoint(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return job_status_mix(db)

    response = TestClient(that_app).get(
        "/api/cadence/job-runs/job-status-mix"
    )
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 4
    assert any(
        row["job"] == "job-a"
        and row["status"] == "success"
        and row["count"] == 1
        for row in payload["jobs"]
    )
    print("PASS")