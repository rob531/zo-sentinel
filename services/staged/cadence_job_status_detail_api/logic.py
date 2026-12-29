"""logic.py -- the service's data/computation layer (one concern, one file).

Uses the real application session and ORM model. The local database setup
below exists only for the __main__ self-test; production code never creates or
configures a database.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any, Dict, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime for timestamp comparisons."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _iso(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat()


def _parse_detail(value: Any) -> Dict[str, Any]:
    """Convert a JSON detail column into an object without assuming its type."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        if isinstance(parsed, dict):
            return parsed
        return {} if parsed is None else {"value": parsed}
    if isinstance(value, list):
        return {"value": value}
    return {"value": value}


def get_cadence_job_status_detail(
    db: Session,
    hours: int = 24,
    job: Optional[str] = None,
) -> Dict[str, Any]:
    """Return cadence run counts, duration statistics, and recent failures."""
    hours = max(1, min(int(hours), 720))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

    statement = select(CadenceJobRun).where(CadenceJobRun.started_at >= cutoff)
    if job is not None:
        statement = statement.where(CadenceJobRun.job == job)

    runs = list(db.execute(statement).scalars().all())
    status_counts: Dict[str, int] = {}
    durations: list[float] = []
    failures: list[Dict[str, Any]] = []

    for run in runs:
        status = str(run.status)
        status_counts[status] = status_counts.get(status, 0) + 1

        if run.started_at is not None and run.finished_at is not None:
            started = _as_utc(run.started_at)
            finished = _as_utc(run.finished_at)
            duration = (finished - started).total_seconds()
            if duration >= 0:
                durations.append(float(duration))

        if status.lower() not in {"success", "ok"}:
            failures.append(
                {
                    "id": int(run.id),
                    "job": str(run.job),
                    "started_at": _iso(run.started_at),
                    "finished_at": _iso(run.finished_at),
                    "rows_affected": int(run.rows_affected or 0),
                    "detail": _parse_detail(run.detail),
                }
            )

    failures.sort(
        key=lambda item: (
            item["started_at"] is not None,
            item["started_at"] or "",
            item["id"],
        ),
        reverse=True,
    )

    mean_duration = sum(durations) / len(durations) if durations else None
    max_duration = max(durations) if durations else None

    return {
        "hours": hours,
        "job": job,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_runs": len(runs),
        "status_counts": [
            {"status": status, "runs": count}
            for status, count in sorted(status_counts.items())
        ],
        "mean_duration_seconds": mean_duration,
        "max_duration_seconds": max_duration,
        "recent_failures": failures[:20],
    }


# Names used by the staged service contract and router.
get_job_status_detail = get_cadence_job_status_detail
get_job_run_status_detail = get_cadence_job_status_detail
build_status_detail = get_cadence_job_status_detail
cadence_job_status_detail = get_cadence_job_status_detail


if __name__ == "__main__":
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
    CadenceJobRun.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as db:
        db.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="daily-sync",
                    status="success",
                    started_at=datetime.now(timezone.utc) - timedelta(hours=2),
                    finished_at=datetime.now(timezone.utc) - timedelta(hours=2, minutes=-1),
                    rows_affected=10,
                    detail={},
                ),
                CadenceJobRun(
                    id=2,
                    job="daily-sync",
                    status="success",
                    started_at=datetime.now(timezone.utc) - timedelta(hours=3),
                    finished_at=datetime.now(timezone.utc) - timedelta(hours=3, minutes=-2),
                    rows_affected=10,
                    detail={},
                ),
                CadenceJobRun(
                    id=3,
                    job="daily-sync",
                    status="failed",
                    started_at=datetime.now(timezone.utc) - timedelta(hours=1),
                    finished_at=datetime.now(timezone.utc) - timedelta(hours=1, minutes=-1),
                    rows_affected=0,
                    detail={"error": "upstream unavailable"},
                ),
            ]
        )
        db.commit()

    def test_session() -> Session:
        with TestSession() as db:
            yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = test_session

    @test_app.get("/api/cadence/job-runs")
    def job_runs(
        hours: int = 24,
        job: Optional[str] = None,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return get_cadence_job_status_detail(db, hours=hours, job=job)

    response = TestClient(test_app).get(
        "/api/cadence/job-runs",
        params={"job": "daily-sync", "hours": 24},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_runs"] == 3
    assert next(
        item["runs"] for item in payload["status_counts"] if item["status"] == "failed"
    ) == 1
    assert len(payload["recent_failures"]) == 1
    assert payload["recent_failures"][0]["detail"] == {"error": "upstream unavailable"}
    print("PASS")