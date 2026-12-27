from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import CadenceJobRun


_OK_STATUSES = {"ok", "success", "healthy"}


def _iso8601(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def _is_ok_status(status: str | None) -> bool:
    return (status or "").strip().lower() in _OK_STATUSES


def _is_failed_status(status: str | None) -> bool:
    return "fail" in (status or "").strip().lower()


def _empty_job_stats(job: str) -> Dict[str, Any]:
    return {
        "job": job,
        "runs": 0,
        "ok_runs": 0,
        "failed_runs": 0,
        "other_status_runs": 0,
        "failure_rate_pct": 0.0,
        "rows_affected_total": 0,
        "last_run_at": None,
    }


def get_job_distribution(db: Session, days: int = 30) -> Dict[str, Any]:
    """Return recent cadence-job run counts and health indicators."""
    if days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    rows: Iterable[CadenceJobRun] = db.execute(
        select(CadenceJobRun).where(CadenceJobRun.started_at >= cutoff)
    ).scalars().all()

    by_job: Dict[str, Dict[str, Any]] = {}
    last_runs: Dict[str, datetime | None] = {}

    for row in rows:
        job = row.job or ""
        stats = by_job.setdefault(job, _empty_job_stats(job))
        stats["runs"] += 1

        status = row.status
        if _is_ok_status(status):
            stats["ok_runs"] += 1
        elif _is_failed_status(status):
            stats["failed_runs"] += 1
        else:
            stats["other_status_runs"] += 1

        stats["rows_affected_total"] += int(row.rows_affected or 0)

        previous_last = last_runs.get(job)
        if row.started_at is not None and (
            previous_last is None or row.started_at > previous_last
        ):
            last_runs[job] = row.started_at

    jobs: List[Dict[str, Any]] = []
    for job in sorted(by_job):
        stats = by_job[job]
        runs = stats["runs"]
        stats["failure_rate_pct"] = (
            round((stats["failed_runs"] / runs) * 100.0, 2) if runs else 0.0
        )
        stats["last_run_at"] = _iso8601(last_runs.get(job))
        jobs.append(stats)

    return {
        "days": days,
        "jobs": jobs,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def job_distribution(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the shorter function name."""
    return get_job_distribution(db, days=days)


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)

    from sqlalchemy.orm import sessionmaker

    session_factory = sessionmaker(bind=engine)
    db = session_factory()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db.add_all(
        [
            CadenceJobRun(
                id=1,
                job="daily-report",
                status="ok",
                started_at=now - timedelta(days=1),
                finished_at=now - timedelta(days=1),
                rows_affected=10,
                detail={},
            ),
            CadenceJobRun(
                id=2,
                job="daily-report",
                status="success",
                started_at=now - timedelta(days=2),
                finished_at=now - timedelta(days=2),
                rows_affected=12,
                detail={},
            ),
            CadenceJobRun(
                id=3,
                job="daily-report",
                status="failed",
                started_at=now - timedelta(days=3),
                finished_at=now - timedelta(days=3),
                rows_affected=0,
                detail={},
            ),
            CadenceJobRun(
                id=4,
                job="nightly-sync",
                status="healthy",
                started_at=now - timedelta(days=1),
                finished_at=now - timedelta(days=1),
                rows_affected=4,
                detail={},
            ),
        ]
    )
    db.commit()

    test_app = FastAPI()

    @test_app.get("/api/cadence/jobs/distribution")
    def distribution(days: int = 30, session: Session = Depends(get_session)):
        return get_job_distribution(session, days=days)

    def override_get_session():
        yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/cadence/jobs/distribution")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["jobs"]) == 2, payload
    failing_job = next(job for job in payload["jobs"] if job["job"] == "daily-report")
    assert failing_job["failed_runs"] == 1, payload
    assert failing_job["failure_rate_pct"] > 0, payload
    for job in payload["jobs"]:
        assert (
            job["ok_runs"] + job["failed_runs"] + job["other_status_runs"]
            == job["runs"]
        ), job

    print("PASS")