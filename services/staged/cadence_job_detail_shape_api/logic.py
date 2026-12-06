"""Logic for the cadence job detail shape API."""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, Mapping, Optional

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


router = APIRouter(prefix="/api")


def _detail_keys(detail: Any) -> set[str]:
    """Return the top-level keys in one detail value."""
    value = detail
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return set()
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return set()
    if isinstance(value, Mapping):
        return {str(key) for key in value.keys()}
    return set()


def _duration_seconds(started_at: Any, finished_at: Any) -> Optional[float]:
    if started_at is None or finished_at is None:
        return None
    try:
        duration = finished_at - started_at
    except TypeError:
        return None
    return duration.total_seconds()


def get_job_detail_shape(db: Session) -> Dict[str, Any]:
    """Build the job detail shape from the real cadence_job_runs table."""
    grouped_rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            func.count(CadenceJobRun.id).label("run_count"),
        )
        .group_by(CadenceJobRun.job, CadenceJobRun.status)
        .order_by(CadenceJobRun.job, CadenceJobRun.status)
    ).all()

    runs = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
            CadenceJobRun.rows_affected,
            CadenceJobRun.detail,
        )
    ).all()

    statuses_by_job: Dict[str, list[Dict[str, Any]]] = defaultdict(list)
    for job, status, run_count in grouped_rows:
        statuses_by_job[job].append(
            {"status": status, "count": int(run_count)}
        )

    durations_by_job: Dict[str, list[float]] = defaultdict(list)
    rows_by_job: Dict[str, list[int]] = defaultdict(list)
    detail_counts_by_job: Dict[str, Counter[str]] = defaultdict(Counter)

    for job, started_at, finished_at, rows_affected, detail in runs:
        duration = _duration_seconds(started_at, finished_at)
        if duration is not None:
            durations_by_job[job].append(duration)
        if rows_affected is not None:
            rows_by_job[job].append(int(rows_affected))
        for key in _detail_keys(detail):
            detail_counts_by_job[job][key] += 1

    jobs: list[Dict[str, Any]] = []
    for job in sorted(statuses_by_job):
        job_durations = durations_by_job.get(job, [])
        job_rows = rows_by_job.get(job, [])
        jobs.append(
            {
                "job": job,
                "runs": sum(item["count"] for item in statuses_by_job[job]),
                "statuses": statuses_by_job[job],
                "avg_duration_seconds": (
                    sum(job_durations) / len(job_durations)
                    if job_durations
                    else 0.0
                ),
                "total_rows_affected": sum(job_rows),
                "max_rows_affected": max(job_rows) if job_rows else 0,
                "detail_keys": [
                    {"key": key, "count": count}
                    for key, count in sorted(detail_counts_by_job.get(job, {}).items())
                ],
            }
        )

    return {
        "jobs": jobs,
        "totals": {
            "runs": sum(item["runs"] for item in jobs),
            "jobs": len(jobs),
        },
    }


@router.get("/cadence/job-detail-shape")
def cadence_job_detail_shape(db: Session = Depends(get_session)) -> Dict[str, Any]:
    return get_job_detail_shape(db)


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    started = datetime(2024, 1, 1, 12, 0, 0)
    finished = datetime(2024, 1, 1, 12, 0, 10)
    with SessionLocal() as db:
        db.add_all(
            [
                CadenceJobRun(
                    job="alpha",
                    status="ok",
                    started_at=started,
                    finished_at=finished,
                    rows_affected=10,
                    detail={"shared": 1, "alpha_only": 1},
                ),
                CadenceJobRun(
                    job="alpha",
                    status="ok",
                    started_at=started,
                    finished_at=finished,
                    rows_affected=5,
                    detail={"shared": 2, "alpha_only": 2},
                ),
                CadenceJobRun(
                    job="alpha",
                    status="failed",
                    started_at=started,
                    finished_at=None,
                    rows_affected=0,
                    detail={"shared": 3, "alpha_only": 3},
                ),
                CadenceJobRun(
                    job="beta",
                    status="ok",
                    started_at=started,
                    finished_at=finished,
                    rows_affected=7,
                    detail={"shared": 1, "beta_only": 1},
                ),
                CadenceJobRun(
                    job="beta",
                    status="ok",
                    started_at=started,
                    finished_at=finished,
                    rows_affected=3,
                    detail={"shared": 2, "beta_only": 2},
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/cadence/job-detail-shape")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2
    assert payload["totals"]["runs"] == 5
    alpha = next(item for item in payload["jobs"] if item["job"] == "alpha")
    assert any(item["key"] == "shared" for item in alpha["detail_keys"])
    print("PASS")


if __name__ == "__main__":
    _self_test()