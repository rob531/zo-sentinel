"""logic.py -- cadence job duration distribution over the real application data layer."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


class JobDuration(BaseModel):
    job: str
    runs: int
    completed: int
    median_seconds: float
    p90_seconds: float
    total_rows_affected: int


class JobDurationResponse(BaseModel):
    jobs: List[JobDuration]


def _duration_seconds(started_at: Any, finished_at: Any) -> float | None:
    if started_at is None or finished_at is None:
        return None

    if isinstance(started_at, str):
        started_at = datetime.fromisoformat(started_at)
    if isinstance(finished_at, str):
        finished_at = datetime.fromisoformat(finished_at)

    if started_at.tzinfo is None and finished_at.tzinfo is not None:
        finished_at = finished_at.replace(tzinfo=None)
    elif finished_at.tzinfo is None and started_at.tzinfo is not None:
        started_at = started_at.replace(tzinfo=None)

    return max(0.0, (finished_at - started_at).total_seconds())


def _percentile(values: List[float], percentile: float) -> float:
    if not values:
        return 0.0

    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def job_duration_distribution(db: Session) -> Dict[str, List[Dict[str, Any]]]:
    """Compute run counts and wall-clock duration statistics by cadence job."""
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
            CadenceJobRun.rows_affected,
        )
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    for job, status, started_at, finished_at, rows_affected in rows:
        name = job or "unknown"
        entry = grouped.setdefault(
            name,
            {"runs": 0, "completed": 0, "durations": [], "total_rows_affected": 0},
        )
        entry["runs"] += 1
        if isinstance(status, str) and status.casefold() == "completed":
            entry["completed"] += 1
        entry["total_rows_affected"] += int(rows_affected or 0)

        duration = _duration_seconds(started_at, finished_at)
        if duration is not None:
            entry["durations"].append(duration)

    result = []
    for name, entry in grouped.items():
        durations = entry["durations"]
        result.append(
            {
                "job": name,
                "runs": int(entry["runs"]),
                "completed": int(entry["completed"]),
                "median_seconds": float(median(durations)) if durations else 0.0,
                "p90_seconds": float(_percentile(durations, 0.90)),
                "total_rows_affected": int(entry["total_rows_affected"]),
            }
        )

    result.sort(key=lambda item: (-item["runs"], item["job"]))
    return {"jobs": result}


router = APIRouter(prefix="/api")


@router.get("/cadence/jobs/duration", response_model=JobDurationResponse)
def cadence_job_duration_distribution(
    db: Session = Depends(get_session),
) -> Dict[str, List[Dict[str, Any]]]:
    return job_duration_distribution(db)


def _self_test() -> None:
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
    CadenceJobRun.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = SessionLocal()
    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    db.add_all(
        [
            CadenceJobRun(
                id=1,
                job="alpha",
                status="completed",
                started_at=base,
                finished_at=base.replace(second=10),
                rows_affected=4,
            ),
            CadenceJobRun(
                id=2,
                job="alpha",
                status="completed",
                started_at=base,
                finished_at=base.replace(second=20),
                rows_affected=6,
            ),
            CadenceJobRun(
                id=3,
                job="alpha",
                status="running",
                started_at=base,
                finished_at=None,
                rows_affected=0,
            ),
            CadenceJobRun(
                id=4,
                job="beta",
                status="completed",
                started_at=base,
                finished_at=base.replace(second=5),
                rows_affected=3,
            ),
            CadenceJobRun(
                id=5,
                job="beta",
                status="completed",
                started_at=base,
                finished_at=base.replace(second=15),
                rows_affected=7,
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/cadence/jobs/duration")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["jobs"]) == 2

    jobs = {item["job"]: item for item in payload["jobs"]}
    assert jobs["alpha"]["runs"] == 3
    assert jobs["alpha"]["completed"] == 2
    assert jobs["alpha"]["median_seconds"] >= 0
    assert jobs["alpha"]["p90_seconds"] >= 0
    assert jobs["beta"]["runs"] == 2
    assert jobs["beta"]["completed"] == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()