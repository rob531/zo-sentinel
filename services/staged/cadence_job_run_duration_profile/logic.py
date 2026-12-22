"""logic.py -- cadence job run duration profiling service."""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any, Iterable, List, Mapping, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


Row = Tuple[Any, Any, Any, Any, Any]


def _row_value(row: Any, index: int, name: str) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    if isinstance(row, (tuple, list)):
        return row[index]
    return getattr(row, name, None)


def _duration_seconds(started_at: Any, finished_at: Any) -> Optional[float]:
    if started_at is None or finished_at is None:
        return None

    if isinstance(started_at, (int, float)) and isinstance(finished_at, (int, float)):
        return float(finished_at - started_at)

    if isinstance(started_at, datetime) and isinstance(finished_at, datetime):
        return (finished_at - started_at).total_seconds()

    if isinstance(started_at, str) and isinstance(finished_at, str):
        try:
            start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
            finish = datetime.fromisoformat(finished_at.replace("Z", "+00:00"))
            return (finish - start).total_seconds()
        except ValueError:
            return None

    try:
        return float((finished_at - started_at).total_seconds())
    except (AttributeError, TypeError, ValueError):
        return None


def profile_job_runs(rows: Iterable[Any]) -> List[dict]:
    """Build duration profiles from cadence job run rows.

    Each row contains ``(job, status, started_at, finished_at, rows_affected)``.
    Runs with a NULL ``finished_at`` are included in run and failure counts,
    but omitted from duration statistics.
    """
    grouped: dict[str, dict[str, Any]] = {}

    for row in rows:
        job = _row_value(row, 0, "job")
        status = _row_value(row, 1, "status")
        started_at = _row_value(row, 2, "started_at")
        finished_at = _row_value(row, 3, "finished_at")

        job_name = str(job) if job is not None else "unknown"
        profile = grouped.setdefault(
            job_name,
            {
                "job": job_name,
                "runs": 0,
                "failures": 0,
                "durations": [],
                "last_run_at": None,
            },
        )

        profile["runs"] += 1
        if status != "ok":
            profile["failures"] += 1

        if started_at is not None:
            previous_last = profile["last_run_at"]
            if previous_last is None or started_at > previous_last:
                profile["last_run_at"] = started_at

        duration = _duration_seconds(started_at, finished_at)
        if duration is not None:
            profile["durations"].append(duration)

    output: List[dict] = []
    for profile in grouped.values():
        durations = sorted(profile.pop("durations"))
        runs = profile["runs"]
        successes = runs - profile["failures"]

        if durations:
            median_seconds = float(median(durations))
            p95_seconds = float(durations[int(0.95 * len(durations)) - 1])
        else:
            median_seconds = None
            p95_seconds = None

        output.append(
            {
                "job": profile["job"],
                "runs": runs,
                "failures": profile["failures"],
                "success_rate": round(successes / runs, 4) if runs else 0.0,
                "median_seconds": median_seconds,
                "p95_seconds": p95_seconds,
                "last_run_at": profile["last_run_at"],
            }
        )

    output.sort(
        key=lambda item: (
            item["median_seconds"] is not None,
            item["median_seconds"] if item["median_seconds"] is not None else float("-inf"),
        ),
        reverse=True,
    )
    return output


def list_cadence_job_runs(db: Session) -> List[Row]:
    """Read the cadence job run fields used by the profiler."""
    result = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
            CadenceJobRun.rows_affected,
        )
    )
    return list(result.all())


def get_duration_profile(db: Session, limit: int = 20) -> dict:
    """Read and profile cadence job runs, applying the requested limit."""
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, 100))
    jobs = profile_job_runs(list_cadence_job_runs(db))
    return {"jobs": jobs[:limit]}


def profile_cadence_job_runs(db: Session, limit: int = 20) -> dict:
    """Compatibility wrapper for the cadence duration-profile operation."""
    return get_duration_profile(db, limit=limit)


if __name__ == "__main__":
    from datetime import timedelta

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

    def test_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = test_get_session

    @test_app.get("/api/cadence/jobs/duration-profile")
    def test_duration_profile(db: Session = Depends(get_session)):
        return get_duration_profile(db)

    base = datetime(2024, 1, 1, 12, 0, 0)
    with TestSession() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="known",
                    status="ok",
                    started_at=base,
                    finished_at=base + timedelta(seconds=10),
                    rows_affected=1,
                ),
                CadenceJobRun(
                    id=2,
                    job="known",
                    status="ok",
                    started_at=base + timedelta(seconds=20),
                    finished_at=base + timedelta(seconds=40),
                    rows_affected=1,
                ),
                CadenceJobRun(
                    id=3,
                    job="known",
                    status="failed",
                    started_at=base + timedelta(seconds=50),
                    finished_at=base + timedelta(seconds=80),
                    rows_affected=0,
                ),
                CadenceJobRun(
                    id=4,
                    job="known",
                    status="ok",
                    started_at=base + timedelta(seconds=90),
                    finished_at=None,
                    rows_affected=0,
                ),
                CadenceJobRun(
                    id=5,
                    job="other",
                    status="ok",
                    started_at=base,
                    finished_at=base + timedelta(seconds=5),
                    rows_affected=1,
                ),
                CadenceJobRun(
                    id=6,
                    job="third",
                    status="ok",
                    started_at=base,
                    finished_at=base + timedelta(seconds=7),
                    rows_affected=1,
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/cadence/jobs/duration-profile")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 3
    known = next(item for item in payload["jobs"] if item["job"] == "known")
    assert known["median_seconds"] == 20.0
    assert known["runs"] == 4
    assert known["failures"] == 1
    assert known["success_rate"] == 0.75
    print("PASS")