"""logic.py -- cadence job runtime trend computation over the real app data layer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


_SUCCESS_STATUSES = {"ok", "success", "succeeded", "completed", "complete"}


def _as_datetime(value: object) -> Optional[datetime]:
    """Convert supported timestamp values to a comparable UTC-naive datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            result = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None

    if result.tzinfo is not None:
        result = result.astimezone(timezone.utc).replace(tzinfo=None)
    return result


def _duration_seconds(started_at: object, finished_at: object) -> Optional[float]:
    started = _as_datetime(started_at)
    finished = _as_datetime(finished_at)
    if started is None or finished is None:
        return None
    return max(0.0, (finished - started).total_seconds())


def _is_ok(status: object, finished_at: object) -> bool:
    if finished_at is None:
        return False
    normalized = str(status or "").strip().lower()
    return normalized in _SUCCESS_STATUSES


def compute_runtime_trend(
    db: Session,
    job: Optional[str] = None,
    days: int = 14,
) -> Dict[str, object]:
    """Return per-job and global runtime statistics for recent cadence runs."""
    try:
        day_count = int(days)
    except (TypeError, ValueError):
        day_count = 14
    day_count = max(1, min(day_count, 90))

    cutoff = datetime.utcnow() - timedelta(days=day_count)
    statement = select(CadenceJobRun).where(CadenceJobRun.started_at >= cutoff)
    if job is not None:
        statement = statement.where(CadenceJobRun.job == job)
    statement = statement.order_by(CadenceJobRun.started_at.asc(), CadenceJobRun.id.asc())

    runs = db.execute(statement).scalars().all()
    grouped: Dict[str, List[CadenceJobRun]] = {}
    for run in runs:
        grouped.setdefault(run.job, []).append(run)

    jobs: List[Dict[str, object]] = []
    all_durations: List[float] = []

    for job_name in sorted(grouped):
        job_runs = grouped[job_name]
        durations = [
            duration
            for duration in (
                _duration_seconds(run.started_at, run.finished_at)
                for run in job_runs
            )
            if duration is not None
        ]
        all_durations.extend(durations)

        ok = sum(
            1
            for run in job_runs
            if _is_ok(run.status, run.finished_at)
        )
        failed = len(job_runs) - ok
        rows_affected_total = sum(
            int(run.rows_affected or 0) for run in job_runs
        )

        jobs.append(
            {
                "job": job_name,
                "runs": len(job_runs),
                "ok": ok,
                "failed": failed,
                "median_seconds": float(median(durations)) if durations else None,
                "max_seconds": float(max(durations)) if durations else None,
                "rows_affected_total": rows_affected_total,
                "last_status": job_runs[-1].status if job_runs else None,
            }
        )

    return {
        "days": day_count,
        "jobs": jobs,
        "global": {
            "median_seconds": float(median(all_durations)) if all_durations else None,
            "max_seconds": float(max(all_durations)) if all_durations else None,
        },
    }


def runtime_trend(
    db: Session,
    job: Optional[str] = None,
    days: int = 14,
) -> Dict[str, object]:
    """Compatibility entry point for callers using the service's short name."""
    return compute_runtime_trend(db, job=job, days=days)


if __name__ == "__main__":
    from contextlib import contextmanager

    from fastapi import FastAPI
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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    @contextmanager
    def test_session():
        session = SessionLocal()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    def override_get_session():
        with test_session() as session:
            yield session

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/cadence/runtime-trend")
    def runtime_trend_endpoint(days: int = 14, job: str | None = None):
        from fastapi import Depends

        session = next(override_get_session())
        try:
            return compute_runtime_trend(session, job=job, days=days)
        finally:
            session.close()

    base = datetime.utcnow() - timedelta(days=2)
    with test_session() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="alpha",
                    status="succeeded",
                    started_at=base,
                    finished_at=base + timedelta(seconds=10),
                    rows_affected=3,
                ),
                CadenceJobRun(
                    id=2,
                    job="alpha",
                    status="succeeded",
                    started_at=base,
                    finished_at=base + timedelta(seconds=10),
                    rows_affected=4,
                ),
                CadenceJobRun(
                    id=3,
                    job="beta",
                    status="failed",
                    started_at=base,
                    finished_at=None,
                    rows_affected=2,
                ),
            ]
        )

    with TestClient(local_app) as client:
        response = client.get("/api/cadence/runtime-trend", params={"days": 14})
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["jobs"]) == 2
        alpha = next(item for item in payload["jobs"] if item["job"] == "alpha")
        assert alpha["median_seconds"] == 10.0
        assert alpha["rows_affected_total"] == 7
        beta = next(item for item in payload["jobs"] if item["job"] == "beta")
        assert beta["failed"] == 1
        assert beta["median_seconds"] is None

    print("PASS")