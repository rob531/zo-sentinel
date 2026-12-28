"""logic.py -- cadence job profile data and computation layer."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from fastapi import Depends
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


class CadenceJobProfile(BaseModel):
    job: str
    run_count: int
    success_count: int
    failure_count: int
    other_count: int
    last_run_at: Optional[str]
    mean_rows_affected: float
    max_rows_affected: int


class CadenceJobProfilesResponse(BaseModel):
    total_jobs: int
    jobs: List[CadenceJobProfile]


def get_cadence_job_profiles(
    db: Session,
    days: int = 7,
    limit: int = 100,
) -> Dict[str, object]:
    """Return per-job cadence run statistics for the requested time window."""
    days = min(max(int(days), 1), 90)
    limit = max(int(limit), 0)
    cutoff = datetime.utcnow() - timedelta(days=days)

    normalized_status = func.lower(func.coalesce(CadenceJobRun.status, ""))
    success_status = normalized_status.in_(("success", "ok", "done"))

    statement = (
        select(
            CadenceJobRun.job,
            func.count().label("run_count"),
            func.sum(
                case((success_status, 1), else_=0)
            ).label("success_count"),
            func.sum(
                case((normalized_status == "failure", 1), else_=0)
            ).label("failure_count"),
            func.sum(
                case((success_status, 0), (normalized_status == "failure", 0), else_=1)
            ).label("other_count"),
            func.max(CadenceJobRun.started_at).label("last_run_at"),
            func.avg(CadenceJobRun.rows_affected).label("mean_rows_affected"),
            func.max(CadenceJobRun.rows_affected).label("max_rows_affected"),
        )
        .where(CadenceJobRun.started_at >= cutoff)
        .group_by(CadenceJobRun.job)
    )

    rows = db.execute(statement).all()
    jobs = []
    for row in rows:
        last_run_at = row.last_run_at
        jobs.append(
            {
                "job": row.job,
                "run_count": int(row.run_count or 0),
                "success_count": int(row.success_count or 0),
                "failure_count": int(row.failure_count or 0),
                "other_count": int(row.other_count or 0),
                "last_run_at": (
                    last_run_at.isoformat() if last_run_at is not None else None
                ),
                "mean_rows_affected": float(row.mean_rows_affected or 0.0),
                "max_rows_affected": int(row.max_rows_affected or 0),
            }
        )

    jobs.sort(key=lambda item: (-item["run_count"], item["job"]))
    if limit:
        jobs = jobs[:limit]

    return {
        "total_jobs": len(rows),
        "jobs": jobs,
    }


def cadence_job_name_profiles(
    db: Session,
    days: int = 7,
    limit: int = 100,
) -> Dict[str, object]:
    """Compatibility wrapper for the cadence job profile computation."""
    return get_cadence_job_profiles(db, days=days, limit=limit)


def cadence_job_profiles_endpoint(
    days: int = 7,
    limit: int = 100,
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """Dependency-injected entry point for the cadence job profile endpoint."""
    return get_cadence_job_profiles(db, days=days, limit=limit)


__all__ = [
    "CadenceJobProfile",
    "CadenceJobProfilesResponse",
    "cadence_job_name_profiles",
    "cadence_job_profiles_endpoint",
    "get_cadence_job_profiles",
]