"""logic.py -- data/computation for the cadence_job_timeline_api service.

Provides a pure function that queries real CadenceJobRun rows and builds a
timeline response. Mirrors the exemplar pattern: imports the real data layer
(app.db, app.models) and works over a SQLAlchemy Session.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _run_dict(row: CadenceJobRun) -> Dict:
    """Convert a CadenceJobRun ORM object into the API dict representation."""
    started = row.started_at
    finished = row.finished_at
    duration_seconds = (
        int((finished - started).total_seconds()) if finished and started else None
    )
    ok = str(row.status).lower() == "success"
    return {
        "id": row.id,
        "job": row.job,
        "status": row.status,
        "started_at": started.isoformat() if started else None,
        "finished_at": finished.isoformat() if finished else None,
        "duration_seconds": duration_seconds,
        "rows_affected": row.rows_affected,
        "ok": ok,
    }


def timeline(
    db: Session, *, job: str, days: int
) -> Dict[str, object]:
    """
    Return timeline data for a given Cadence job.

    The result shape matches the contract expected by the router:

    {
        "job": <job>,
        "days": <days>,
        "runs": [<run dict>, ...],
        "summary": {
            "runs": <int>,
            "failures": <int>,
            "success_rate": <float>,
            "total_rows_affected": <int>,
        },
    }
    """
    cutoff = datetime.utcnow() - timedelta(days=days)

    stmt = (
        select(CadenceJobRun)
        .where(CadenceJobRun.job == job)
        .where(CadenceJobRun.started_at >= cutoff)
        .order_by(CadenceJobRun.started_at.desc())
    )
    rows: List[CadenceJobRun] = db.execute(stmt).scalars().all()

    runs = [_run_dict(r) for r in rows]

    total = len(runs)
    failures = sum(1 for r in runs if not r["ok"])
    successes = total - failures
    success_rate = successes / total if total else 0.0
    total_rows_affected = sum(r["rows_affected"] or 0 for r in runs)

    summary = {
        "runs": total,
        "failures": failures,
        "success_rate": success_rate,
        "total_rows_affected": total_rows_affected,
    }

    return {"job": job, "days": days, "runs": runs, "summary": summary}


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # The self‑test builds a tiny in‑memory SQLite DB, seeds it with four
    # CadenceJobRun rows (three successes, one failure) and exercises the
    # timeline() function.
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base  # type: ignore  # Base is defined in app.db

    # ------------------------------------------------------------------- #
    # Setup in‑memory DB and dependency override
    # ------------------------------------------------------------------- #
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session() -> Session:
        return SessionLocal()

    app = FastAPI()
    app.dependency_overrides[get_session] = override_get_session

    # ------------------------------------------------------------------- #
    # Seed data
    # ------------------------------------------------------------------- #
    now = datetime.utcnow()
    with SessionLocal() as sess:
        runs_to_add = [
            CadenceJobRun(
                id=1,
                job="my_job",
                status="success",
                started_at=now - timedelta(hours=5),
                finished_at=now - timedelta(hours=4, minutes=55),
                rows_affected=10,
                detail="run 1",
            ),
            CadenceJobRun(
                id=2,
                job="my_job",
                status="success",
                started_at=now - timedelta(hours=3),
                finished_at=now - timedelta(hours=2, minutes=50),
                rows_affected=20,
                detail="run 2",
            ),
            CadenceJobRun(
                id=3,
                job="my_job",
                status="failed",
                started_at=now - timedelta(hours=2),
                finished_at=now - timedelta(hours=1, minutes=58),
                rows_affected=5,
                detail="run 3",
            ),
            CadenceJobRun(
                id=4,
                job="my_job",
                status="success",
                started_at=now - timedelta(minutes=30),
                finished_at=now - timedelta(minutes=25),
                rows_affected=15,
                detail="run 4",
            ),
        ]
        sess.add_all(runs_to_add)
        sess.commit()

    # ------------------------------------------------------------------- #
    # Execute logic
    # ------------------------------------------------------------------- #
    with SessionLocal() as db:
        result = timeline(db, job="my_job", days=2)

    # ------------------------------------------------------------------- #
    # Assertions per contract
    # ------------------------------------------------------------------- #
    assert result["job"] == "my_job"
    assert result["days"] == 2
    assert isinstance(result["runs"], list)
    assert len(result["runs"]) == 4
    assert result["summary"]["failures"] == 1
    for run in result["runs"]:
        assert "duration_seconds" in run
        assert "ok" in run

    print("PASS")