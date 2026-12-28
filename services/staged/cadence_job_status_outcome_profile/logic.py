"""logic.py -- cadence job status outcome profile computation."""

from __future__ import annotations

from datetime import datetime
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _duration_seconds(started_at: Any, finished_at: Any) -> Optional[float]:
    if started_at is None or finished_at is None:
        return None
    if isinstance(started_at, str):
        started_at = datetime.fromisoformat(started_at)
    if isinstance(finished_at, str):
        finished_at = datetime.fromisoformat(finished_at)
    return (finished_at - started_at).total_seconds()


def _profile_rows(rows: List[CadenceJobRun]) -> Dict[str, Any]:
    by_job: Dict[str, List[CadenceJobRun]] = {}
    for row in rows:
        by_job.setdefault(str(row.job), []).append(row)

    job_profiles: List[Dict[str, Any]] = []
    total_ok = 0

    for job in sorted(by_job):
        job_rows = by_job[job]
        statuses = [str(row.status) for row in job_rows]
        ok = statuses.count("ok")
        failed = statuses.count("failed")
        skipped = statuses.count("skipped")
        durations = [
            duration
            for row in job_rows
            if (duration := _duration_seconds(row.started_at, row.finished_at))
            is not None
        ]
        rows_affected = sum(
            int(row.rows_affected)
            for row in job_rows
            if row.rows_affected is not None
        )

        total_ok += ok
        job_profiles.append(
            {
                "job": job,
                "runs": len(job_rows),
                "ok": ok,
                "failed": failed,
                "skipped": skipped,
                "success_rate": float(ok / len(job_rows)) if job_rows else 0.0,
                "median_duration_seconds": (
                    float(median(durations)) if durations else None
                ),
                "rows_affected": rows_affected,
            }
        )

    total_runs = len(rows)
    return {
        "totals": {
            "jobs": len(job_profiles),
            "runs": total_runs,
            "success_rate": float(total_ok / total_runs) if total_runs else 0.0,
        },
        "by_job": job_profiles,
    }


def cadence_job_status_outcome_profile(db: Session) -> Dict[str, Any]:
    """Build the outcome profile from the real cadence job run records."""
    rows = list(db.execute(select(CadenceJobRun)).scalars())
    return _profile_rows(rows)


get_cadence_job_status_outcome_profile = cadence_job_status_outcome_profile
build_cadence_job_status_outcome_profile = cadence_job_status_outcome_profile
get_job_outcome_profile = cadence_job_status_outcome_profile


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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestSession()

    base = datetime(2024, 1, 1, 12, 0, 0)
    test_db.add_all(
        [
            CadenceJobRun(
                id=1,
                job="mcp_scanner",
                status="ok",
                started_at=base,
                finished_at=base.replace(second=10),
                rows_affected=4,
                detail="completed",
            ),
            CadenceJobRun(
                id=2,
                job="mcp_scanner",
                status="ok",
                started_at=base,
                finished_at=base.replace(second=20),
                rows_affected=6,
                detail="completed",
            ),
            CadenceJobRun(
                id=3,
                job="mcp_scanner",
                status="failed",
                started_at=base,
                finished_at=base.replace(second=5),
                rows_affected=0,
                detail="failed",
            ),
            CadenceJobRun(
                id=4,
                job="trust_synthesiser",
                status="ok",
                started_at=base,
                finished_at=base.replace(second=15),
                rows_affected=3,
                detail="completed",
            ),
            CadenceJobRun(
                id=5,
                job="trust_synthesiser",
                status="skipped",
                started_at=base,
                finished_at=base.replace(second=1),
                rows_affected=0,
                detail="skipped",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    def override_get_session():
        yield test_db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/cadence/job-outcome-profile")
    def job_outcome_profile(db: Session = Depends(get_session)):
        return cadence_job_status_outcome_profile(db)

    response = TestClient(test_app).get("/api/cadence/job-outcome-profile")
    payload = response.json()
    assert response.status_code == 200
    assert payload["totals"]["runs"] == 5
    assert len(payload["by_job"]) == 2
    assert any(
        job["job"] == "mcp_scanner" and job["failed"] == 1
        for job in payload["by_job"]
    )
    assert all(
        isinstance(job["success_rate"], float)
        and 0 <= job["success_rate"] <= 1
        for job in payload["by_job"]
    )

    test_db.close()
    test_engine.dispose()
    print("PASS")