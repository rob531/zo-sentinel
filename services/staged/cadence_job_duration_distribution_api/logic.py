"""logic.py -- cadence job duration distribution data and computation layer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any, Dict, Iterable, List, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


_SUCCESS_STATUSES = {
    "ok",
    "success",
    "succeeded",
    "complete",
    "completed",
    "done",
}
_FAILURE_STATUSES = {
    "failed",
    "failure",
    "error",
    "errored",
}


def _percentile_nearest_rank(values: Sequence[float], percentile: float) -> float:
    """Return a nearest-rank percentile without using database percentile SQL."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, int((percentile * len(ordered) + 0.999999) // 1) - 1)
    return float(ordered[index])


def _duration_seconds(row: CadenceJobRun) -> float | None:
    if row.started_at is None or row.finished_at is None:
        return None

    started_at = row.started_at
    finished_at = row.finished_at
    if started_at.tzinfo is None and finished_at.tzinfo is not None:
        finished_at = finished_at.replace(tzinfo=None)
    elif started_at.tzinfo is not None and finished_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=None)

    seconds = (finished_at - started_at).total_seconds()
    return max(0.0, float(seconds))


def duration_distribution(db: Session, days: int) -> Dict[str, Any]:
    """Compute duration statistics for jobs started during the requested window."""
    days = int(days)
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(0, days))
    rows = db.execute(
        select(CadenceJobRun).where(CadenceJobRun.started_at >= cutoff)
    ).scalars().all()

    grouped: Dict[str, List[CadenceJobRun]] = {}
    for row in rows:
        grouped.setdefault(str(row.job), []).append(row)

    jobs: List[Dict[str, Any]] = []
    for job in sorted(grouped):
        job_rows = grouped[job]
        durations = [
            duration
            for duration in (_duration_seconds(row) for row in job_rows)
            if duration is not None
        ]
        ok_runs = 0
        failed_runs = 0
        rows_affected_sum = 0

        for row in job_rows:
            status = str(row.status or "").strip().lower()
            if status in _SUCCESS_STATUSES:
                ok_runs += 1
            elif status in _FAILURE_STATUSES:
                failed_runs += 1
            rows_affected_sum += int(row.rows_affected or 0)

        jobs.append(
            {
                "job": job,
                "runs": len(job_rows),
                "ok_runs": ok_runs,
                "failed_runs": failed_runs,
                "median_seconds": float(median(durations)) if durations else 0.0,
                "p90_seconds": _percentile_nearest_rank(durations, 0.90),
                "rows_affected_sum": rows_affected_sum,
            }
        )

    return {
        "days": days,
        "total_runs": len(rows),
        "jobs": jobs,
    }


def get_duration_distribution(db: Session, days: int) -> Dict[str, Any]:
    """Compatibility entry point for routers and service contracts."""
    return duration_distribution(db, days)


def _run_self_test() -> None:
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
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestingSession()

    now = datetime.now(timezone.utc)
    records = [
        CadenceJobRun(
            id=1,
            job="example-job",
            status="success",
            started_at=now - timedelta(hours=2),
            finished_at=now - timedelta(hours=1, minutes=59),
            rows_affected=3,
            detail="first",
        ),
        CadenceJobRun(
            id=2,
            job="example-job",
            status="failed",
            started_at=now - timedelta(hours=1),
            finished_at=now - timedelta(minutes=59),
            rows_affected=2,
            detail="second",
        ),
        CadenceJobRun(
            id=3,
            job="other-job",
            status="success",
            started_at=now - timedelta(days=2),
            finished_at=now - timedelta(days=2, minutes=59),
            rows_affected=5,
            detail="third",
        ),
        CadenceJobRun(
            id=4,
            job="other-job",
            status="success",
            started_at=now - timedelta(days=1),
            finished_at=now - timedelta(days=1, minutes=59),
            rows_affected=4,
            detail="fourth",
        ),
    ]
    session.add_all(records)
    session.commit()

    def override_get_session() -> Iterable[Session]:
        yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/cadence/jobs/duration-distribution")
    def duration_distribution_endpoint(
        days: int = 7,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return duration_distribution(db, days)

    response = TestClient(that_app).get(
        "/api/cadence/jobs/duration-distribution", params={"days": 7}
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_runs"] == 4
    assert len(payload["jobs"]) == 2
    example = next(job for job in payload["jobs"] if job["job"] == "example-job")
    assert example["runs"] == 2
    assert example["median_seconds"] > 0
    print("PASS")


if __name__ == "__main__":
    _run_self_test()