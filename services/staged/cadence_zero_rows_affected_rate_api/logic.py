"""logic.py -- cadence zero-row analysis over the real application data layer."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _as_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None

    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fetch_cadence_job_runs(db: Session) -> List[Dict[str, Any]]:
    """Read the cadence execution ledger using the real ORM model."""
    result = db.execute(
        select(
            CadenceJobRun.id,
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
            CadenceJobRun.rows_affected,
        )
    ).all()

    return [
        {
            "id": row.id,
            "job": row.job,
            "status": row.status,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
            "rows_affected": row.rows_affected,
        }
        for row in result
    ]


def zero_effect_analysis(
    rows: list[dict], window_days: int = 7
) -> dict:
    """Rank jobs by the proportion of successful executions that affect no rows."""
    window_days = int(window_days)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=window_days)

    grouped: Dict[str, List[Mapping[str, Any]]] = {}
    filtered_rows: List[Mapping[str, Any]] = []

    for row in rows:
        started_at = _as_datetime(row.get("started_at"))
        if started_at is not None and not (cutoff <= started_at <= now):
            continue

        filtered_rows.append(row)
        job = str(row.get("job") or "unknown")
        grouped.setdefault(job, []).append(row)

    jobs: List[Dict[str, Any]] = []
    stuck_jobs: List[str] = []

    for job, job_rows in grouped.items():
        runs = len(job_rows)
        success_runs = sum(1 for row in job_rows if row.get("status") == "success")

        zero_rows_runs = 0
        unknown_rows_runs = 0
        working_values: List[float] = []
        duration_values: List[float] = []
        missing_started_at_runs = 0

        for row in job_rows:
            rows_affected = _number(row.get("rows_affected"))
            if rows_affected is None:
                unknown_rows_runs += 1
            elif rows_affected == 0:
                zero_rows_runs += 1
            elif rows_affected > 0:
                working_values.append(rows_affected)

            started_at = _as_datetime(row.get("started_at"))
            finished_at = _as_datetime(row.get("finished_at"))
            if started_at is None:
                missing_started_at_runs += 1
            if started_at is not None and finished_at is not None:
                duration_values.append(float((finished_at - started_at).seconds))

        zero_effect_rate = float(zero_rows_runs / runs) if runs else 0.0
        mean_rows_when_working = (
            float(sum(working_values) / len(working_values))
            if working_values
            else 0.0
        )
        mean_duration_seconds = (
            float(sum(duration_values) / len(duration_values))
            if duration_values
            else 0.0
        )

        job_result = {
            "job": job,
            "runs": runs,
            "success_runs": success_runs,
            "zero_rows_runs": zero_rows_runs,
            "unknown_rows_runs": unknown_rows_runs,
            "zero_effect_rate": zero_effect_rate,
            "mean_rows_when_working": mean_rows_when_working,
            "mean_duration_seconds": mean_duration_seconds,
            "missing_started_at_runs": missing_started_at_runs,
        }
        jobs.append(job_result)

        if runs >= 3 and zero_effect_rate == 1.0:
            stuck_jobs.append(job)

    return {
        "window_days": window_days,
        "jobs": jobs,
        "stuck_jobs": stuck_jobs,
        "total_runs": len(filtered_rows),
    }


if __name__ == "__main__":
    now = datetime.now(timezone.utc)
    sample = [
        {
            "id": 1,
            "job": "score_ingest",
            "status": "success",
            "started_at": now,
            "finished_at": now + timedelta(seconds=1),
            "rows_affected": 0,
        },
        {
            "id": 2,
            "job": "score_ingest",
            "status": "success",
            "started_at": now,
            "finished_at": now + timedelta(seconds=1),
            "rows_affected": 0,
        },
        {
            "id": 3,
            "job": "score_ingest",
            "status": "success",
            "started_at": now,
            "finished_at": now + timedelta(seconds=1),
            "rows_affected": 0,
        },
        {
            "id": 4,
            "job": "listing_scan",
            "status": "success",
            "started_at": now,
            "finished_at": now + timedelta(seconds=1),
            "rows_affected": 10,
        },
        {
            "id": 5,
            "job": "listing_scan",
            "status": "success",
            "started_at": now,
            "finished_at": now + timedelta(seconds=1),
            "rows_affected": 20,
        },
        {
            "id": 6,
            "job": "listing_scan",
            "status": "success",
            "started_at": now,
            "finished_at": now + timedelta(seconds=1),
            "rows_affected": 30,
        },
    ]
    result = zero_effect_analysis(sample)
    assert result["total_runs"] == 6
    assert len(result["jobs"]) == 2
    assert next(job for job in result["jobs"] if job["job"] == "score_ingest")[
        "zero_rows_runs"
    ] == 3
    assert next(job for job in result["jobs"] if job["job"] == "score_ingest")[
        "zero_effect_rate"
    ] == 1.0
    assert next(job for job in result["jobs"] if job["job"] == "score_ingest")[
        "mean_rows_when_working"
    ] == 0.0
    assert next(job for job in result["jobs"] if job["job"] == "listing_scan")[
        "mean_rows_when_working"
    ] == 20.0
    assert "score_ingest" in result["stuck_jobs"]
    print("PASS")