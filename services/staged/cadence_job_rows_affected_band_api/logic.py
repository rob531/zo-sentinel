"""Data and computation layer for cadence job rows-affected bands."""
from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


BANDS = ("0", "1-10", "11-100", "101-1000", "1000+")


def _band_for_rows(rows_affected: int | None) -> str:
    value = rows_affected or 0
    if value <= 0:
        return "0"
    if value <= 10:
        return "1-10"
    if value <= 100:
        return "11-100"
    if value <= 1000:
        return "101-1000"
    return "1000+"


def _duration_seconds(started_at: datetime | None, finished_at: datetime | None) -> float | None:
    if started_at is None or finished_at is None:
        return None

    if started_at.tzinfo is not None and finished_at.tzinfo is None:
        finished_at = finished_at.replace(tzinfo=started_at.tzinfo)
    elif started_at.tzinfo is None and finished_at.tzinfo is not None:
        started_at = started_at.replace(tzinfo=finished_at.tzinfo)

    return max(0.0, (finished_at - started_at).total_seconds())


def cadence_job_rows_affected_band(db: Session) -> Dict[str, List[Dict[str, object]]]:
    """Return rows-affected band counts and average run duration by job."""
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.rows_affected,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
        )
    ).all()

    grouped: Dict[str, Dict[str, object]] = {}
    for job, rows_affected, started_at, finished_at in rows:
        job_name = job or "unknown"
        job_data = grouped.setdefault(
            job_name,
            {
                "total_runs": 0,
                "bands": {band: 0 for band in BANDS},
                "durations": [],
            },
        )
        job_data["total_runs"] = int(job_data["total_runs"]) + 1
        job_data["bands"][_band_for_rows(rows_affected)] += 1

        duration = _duration_seconds(started_at, finished_at)
        if duration is not None:
            job_data["durations"].append(duration)

    jobs: List[Dict[str, object]] = []
    for job_name in sorted(grouped):
        job_data = grouped[job_name]
        durations = job_data["durations"]
        average_duration = sum(durations) / len(durations) if durations else 0.0
        jobs.append(
            {
                "job": job_name,
                "total_runs": int(job_data["total_runs"]),
                "bands": [
                    {"band": band, "count": int(job_data["bands"][band])}
                    for band in BANDS
                ],
                "avg_duration_seconds": float(average_duration),
            }
        )

    return {"jobs": jobs}


def get_rows_affected_band(db: Session) -> Dict[str, List[Dict[str, object]]]:
    """Compatibility entry point for the rows-affected band endpoint."""
    return cadence_job_rows_affected_band(db)


def rows_affected_band(db: Session) -> Dict[str, List[Dict[str, object]]]:
    """Compatibility entry point for the rows-affected band endpoint."""
    return cadence_job_rows_affected_band(db)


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
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        base = datetime(2024, 1, 1, 12, 0, 0)
        test_db.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="alpha",
                    status="completed",
                    started_at=base,
                    finished_at=base + timedelta(seconds=10),
                    rows_affected=0,
                    detail={},
                ),
                CadenceJobRun(
                    id=2,
                    job="alpha",
                    status="completed",
                    started_at=base,
                    finished_at=base + timedelta(seconds=20),
                    rows_affected=10,
                    detail={},
                ),
                CadenceJobRun(
                    id=3,
                    job="beta",
                    status="completed",
                    started_at=base,
                    finished_at=base + timedelta(seconds=30),
                    rows_affected=100,
                    detail={},
                ),
                CadenceJobRun(
                    id=4,
                    job="beta",
                    status="completed",
                    started_at=base,
                    finished_at=base + timedelta(seconds=50),
                    rows_affected=500,
                    detail={},
                ),
            ]
        )
        test_db.commit()

    that_app = FastAPI()

    @that_app.get("/api/cadence/rows-affected-band")
    def rows_affected_band_endpoint(db: Session = Depends(get_session)):
        return cadence_job_rows_affected_band(db)

    that_app.dependency_overrides[get_session] = lambda: TestSession()
    with TestClient(that_app) as client:
        response = client.get("/api/cadence/rows-affected-band")
        assert response.status_code == 200
        payload = response.json()
        jobs = {item["job"]: item for item in payload["jobs"]}
        assert set(jobs) == {"alpha", "beta"}
        for item in jobs.values():
            assert sum(band["count"] for band in item["bands"]) == item["total_runs"]
            assert isinstance(item["avg_duration_seconds"], (int, float))

    print("PASS")