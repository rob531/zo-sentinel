"""Logic for the cadence job-name profile service."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def job_name_profile(db: Session) -> List[Dict[str, Any]]:
    """Return run statistics grouped by cadence job name."""
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
            CadenceJobRun.rows_affected,
            CadenceJobRun.detail,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for job, status, started_at, finished_at, rows_affected, _detail in rows:
        job_name = job or "unknown"
        group = grouped.setdefault(
            job_name,
            {
                "job": job_name,
                "runs": 0,
                "successes": 0,
                "failures": 0,
                "rows_affected_total": 0,
                "last_finished_at": None,
                "_durations": [],
            },
        )

        group["runs"] += 1
        if status == "success":
            group["successes"] += 1
        elif status == "failed":
            group["failures"] += 1

        if rows_affected is not None:
            group["rows_affected_total"] += int(rows_affected)

        if finished_at is not None:
            if (
                group["last_finished_at"] is None
                or finished_at > group["last_finished_at"]
            ):
                group["last_finished_at"] = finished_at

        if started_at is not None and finished_at is not None:
            group["_durations"].append(
                (finished_at - started_at).total_seconds()
            )

    result: List[Dict[str, Any]] = []
    for group in grouped.values():
        durations = sorted(group.pop("_durations"))
        median: Optional[float]
        if not durations:
            median = None
        else:
            middle = len(durations) // 2
            if len(durations) % 2:
                median = float(durations[middle])
            else:
                median = (durations[middle - 1] + durations[middle]) / 2.0

        group["median_duration_seconds"] = median
        result.append(group)

    result.sort(key=lambda item: item["job"])
    return result


get_job_name_profile = job_name_profile


if __name__ == "__main__":
    from datetime import timedelta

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

    base = datetime(2024, 1, 1, 12, 0, 0)
    testing_session.add_all(
        [
            CadenceJobRun(
                job="alpha",
                status="success",
                started_at=base,
                finished_at=base + timedelta(seconds=10),
                rows_affected=2,
                detail="ok",
            ),
            CadenceJobRun(
                job="alpha",
                status="success",
                started_at=base + timedelta(minutes=1),
                finished_at=base + timedelta(minutes=1, seconds=20),
                rows_affected=3,
                detail="ok",
            ),
            CadenceJobRun(
                job="alpha",
                status="failed",
                started_at=base + timedelta(minutes=2),
                finished_at=base + timedelta(minutes=2, seconds=30),
                rows_affected=2,
                detail="failed",
            ),
            CadenceJobRun(
                job="beta",
                status="success",
                started_at=base + timedelta(minutes=3),
                finished_at=base + timedelta(minutes=3, seconds=15),
                rows_affected=1,
                detail="ok",
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()

    @test_app.get("/api/cadence/job-name-profile")
    def profile_endpoint(db: Session = Depends(get_session)):
        jobs = job_name_profile(db)
        return {
            "total_runs": sum(item["runs"] for item in jobs),
            "jobs": jobs,
        }

    test_app.dependency_overrides[get_session] = lambda: testing_session
    response = TestClient(test_app).get("/api/cadence/job-name-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_runs"] == 4
    alpha = next(item for item in payload["jobs"] if item["job"] == "alpha")
    assert alpha["failures"] == 1
    assert alpha["rows_affected_total"] == 7
    print("PASS")