"""logic.py -- cadence job status rollup computation over the real app models."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def compute_cadence_job_status_rollup(conn: Session) -> list[dict]:
    """Return one deterministic rollup row for each job and status pair."""
    rows = conn.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            func.count(),
            func.coalesce(func.sum(CadenceJobRun.rows_affected), 0),
            func.max(CadenceJobRun.started_at),
            func.max(CadenceJobRun.finished_at),
        )
        .group_by(CadenceJobRun.job, CadenceJobRun.status)
        .order_by(CadenceJobRun.job.asc(), CadenceJobRun.status.asc())
    ).all()

    return [
        {
            "job": job,
            "status": status,
            "run_count": int(run_count),
            "rows_affected_sum": int(rows_affected_sum),
            "last_started_at": _iso(last_started_at),
            "last_finished_at": _iso(last_finished_at),
        }
        for job, status, run_count, rows_affected_sum, last_started_at, last_finished_at in rows
    ]


def _self_test() -> None:
    from datetime import datetime

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="scan",
                    status="ok",
                    started_at=datetime(2025, 1, 1, 10, 0, 0),
                    finished_at=datetime(2025, 1, 1, 10, 1, 0),
                    rows_affected=3,
                ),
                CadenceJobRun(
                    id=2,
                    job="scan",
                    status="ok",
                    started_at=datetime(2025, 1, 1, 11, 0, 0),
                    finished_at=datetime(2025, 1, 1, 11, 1, 0),
                    rows_affected=4,
                ),
                CadenceJobRun(
                    id=3,
                    job="scan",
                    status="failed",
                    started_at=datetime(2025, 1, 1, 12, 0, 0),
                    finished_at=datetime(2025, 1, 1, 12, 1, 0),
                    rows_affected=None,
                ),
                CadenceJobRun(
                    id=4,
                    job="ingest",
                    status="ok",
                    started_at=datetime(2025, 1, 1, 13, 0, 0),
                    finished_at=datetime(2025, 1, 1, 13, 1, 0),
                    rows_affected=2,
                ),
            ]
        )
        session.commit()

        that_app = FastAPI()

        def override_get_session():
            yield session

        that_app.dependency_overrides[get_session] = override_get_session

        @that_app.get("/api/cadence/jobs/status-rollup")
        def status_rollup(conn: Session = Depends(get_session)):
            return {"jobs": compute_cadence_job_status_rollup(conn)}

        result = compute_cadence_job_status_rollup(session)
        assert len(result) == 3
        assert len({row["job"] for row in result}) == 2
        scan_ok = next(
            row for row in result if row["job"] == "scan" and row["status"] == "ok"
        )
        assert scan_ok["run_count"] == 2
        assert scan_ok["rows_affected_sum"] == 7
        assert all(
            set(row) == {
                "job",
                "status",
                "run_count",
                "rows_affected_sum",
                "last_started_at",
                "last_finished_at",
            }
            for row in result
        )
        assert result == sorted(
            result, key=lambda row: (row["job"], row["status"])
        )

    print("PASS")


if __name__ == "__main__":
    _self_test()