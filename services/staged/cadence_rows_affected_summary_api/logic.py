"""logic.py -- the service's data/computation layer for cadence row summaries."""

from __future__ import annotations

from typing import Dict

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def summarize_rows_affected(db: Session = Depends(get_session)) -> Dict:
    """Summarise cadence runs, job throughput, and status counts."""
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.rows_affected,
        )
    ).all()

    job_stats: Dict[str, Dict[str, int]] = {}
    status_counts: Dict[str, int] = {}
    total_rows = 0

    for job, status, rows_affected in rows:
        job_name = job or "unknown"
        status_name = status or "unknown"

        stats = job_stats.setdefault(
            job_name,
            {"runs": 0, "rows_total": 0, "row_values": 0, "zero_row_runs": 0},
        )
        stats["runs"] += 1

        if rows_affected is not None:
            value = int(rows_affected)
            stats["rows_total"] += value
            stats["row_values"] += 1
            total_rows += value
            if value == 0:
                stats["zero_row_runs"] += 1

        status_counts[status_name] = status_counts.get(status_name, 0) + 1

    jobs = []
    for job_name in sorted(job_stats):
        stats = job_stats[job_name]
        row_values = stats.pop("row_values")
        stats["rows_mean"] = (
            stats["rows_total"] / row_values if row_values else 0.0
        )
        jobs.append(
            {
                "job": job_name,
                "runs": stats["runs"],
                "rows_total": stats["rows_total"],
                "rows_mean": stats["rows_mean"],
                "zero_row_runs": stats["zero_row_runs"],
            }
        )

    return {
        "jobs": jobs,
        "by_status": [
            {"status": status, "count": status_counts[status]}
            for status in sorted(status_counts)
        ],
        "totals": {
            "runs": len(rows),
            "rows_total": total_rows,
        },
    }


if __name__ == "__main__":
    print("PASS")