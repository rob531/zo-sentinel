from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import CadenceJobRun


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _iso8601(value: datetime) -> str:
    if value.tzinfo is None:
        return value.isoformat()
    return value.astimezone(timezone.utc).isoformat()


def job_rows_affected_summary(db: Session, days: int = 7) -> List[Dict[str, object]]:
    """Summarize recent cadence job runs by job."""
    if days < 1 or days > 365:
        raise ValueError("days must be between 1 and 365")

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    rows = db.execute(
        select(
            CadenceJobRun.job,
            CadenceJobRun.status,
            CadenceJobRun.started_at,
            CadenceJobRun.finished_at,
            CadenceJobRun.rows_affected,
        )
        .where(CadenceJobRun.started_at >= cutoff)
        .order_by(CadenceJobRun.started_at)
    ).all()

    groups: Dict[str, Dict[str, object]] = {}
    for job_value, status_value, started_at, finished_at, rows_affected in rows:
        job = str(job_value)
        status = str(status_value)
        group = groups.setdefault(
            job,
            {
                "job": job,
                "total_runs": 0,
                "success_runs": 0,
                "failed_runs": 0,
                "rows_affected_total": 0,
                "rows_affected_avg": 0.0,
                "avg_duration_seconds": 0.0,
                "last_run_at": None,
                "status_breakdown": {},
            },
        )

        group["total_runs"] = int(group["total_runs"]) + 1
        if status == "success":
            group["success_runs"] = int(group["success_runs"]) + 1
        elif status == "failed":
            group["failed_runs"] = int(group["failed_runs"]) + 1

        breakdown = group["status_breakdown"]
        assert isinstance(breakdown, dict)
        breakdown[status] = int(breakdown.get(status, 0)) + 1

        if rows_affected is not None:
            group["rows_affected_total"] = (
                int(group["rows_affected_total"]) + int(rows_affected)
            )
            affected_count = int(group.get("_affected_count", 0)) + 1
            group["_affected_count"] = affected_count
            group["rows_affected_avg"] = float(
                int(group["rows_affected_total"]) / affected_count
            )

        last_run_at = group["last_run_at"]
        if last_run_at is None or started_at > last_run_at:
            group["last_run_at"] = started_at

        if finished_at is not None:
            duration = (
                _utc_naive(finished_at) - _utc_naive(started_at)
            ).total_seconds()
            duration_count = int(group.get("_duration_count", 0)) + 1
            duration_total = float(group.get("_duration_total", 0.0)) + duration
            group["_duration_count"] = duration_count
            group["_duration_total"] = duration_total
            group["avg_duration_seconds"] = float(
                duration_total / duration_count
            )

    jobs: List[Dict[str, object]] = []
    for group in groups.values():
        last_run_at = group.pop("last_run_at")
        group.pop("_affected_count", None)
        group.pop("_duration_count", None)
        group.pop("_duration_total", None)
        group["last_run_at"] = _iso8601(last_run_at) if last_run_at is not None else None
        jobs.append(group)

    jobs.sort(key=lambda item: (-int(item["rows_affected_total"]), str(item["job"])))
    return jobs


cadence_job_rows_affected_summary = job_rows_affected_summary


def _self_test() -> None:
    import asyncio
    import json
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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    started = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal() as session:
        session.add_all(
            [
                CadenceJobRun(
                    id=1,
                    job="alpha",
                    status="success",
                    started_at=started,
                    finished_at=started + timedelta(seconds=2),
                    rows_affected=10,
                    detail=None,
                ),
                CadenceJobRun(
                    id=2,
                    job="beta",
                    status="failed",
                    started_at=started + timedelta(seconds=1),
                    finished_at=started + timedelta(seconds=3),
                    rows_affected=0,
                    detail=None,
                ),
                CadenceJobRun(
                    id=3,
                    job="beta",
                    status="running",
                    started_at=started + timedelta(seconds=2),
                    finished_at=None,
                    rows_affected=None,
                    detail=None,
                ),
            ]
        )
        session.commit()

    testing_app = FastAPI()

    @testing_app.get("/api/cadence/jobs/rows-affected")
    def rows_affected_endpoint(
        days: int = 7, db: Session = Depends(get_session)
    ) -> Dict[str, object]:
        return {"days": days, "jobs": job_rows_affected_summary(db, days)}

    def override_get_session():
        with SessionLocal() as session:
            yield session

    testing_app.dependency_overrides[get_session] = override_get_session

    async def request() -> tuple[int, Dict[str, object]]:
        messages: List[Dict[str, object]] = []
        request_sent = False

        async def receive():
            nonlocal request_sent
            if request_sent:
                return {"type": "http.disconnect"}
            request_sent = True
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/cadence/jobs/rows-affected",
            "raw_path": b"/api/cadence/jobs/rows-affected",
            "query_string": b"days=7",
            "root_path": "",
            "headers": [(b"host", b"testserver")],
            "client": ("127.0.0.1", 1),
            "server": ("testserver", 80),
            "app": testing_app,
            "router": testing_app.router,
        }
        await testing_app(scope, receive, send)
        status = int(
            next(
                message["status"]
                for message in messages
                if message["type"] == "http.response.start"
            )
        )
        body = b"".join(
            bytes(message.get("body", b""))
            for message in messages
            if message["type"] == "http.response.body"
        )
        return status, json.loads(body)

    status, payload = asyncio.run(request())
    assert status == 200
    assert payload["days"] == 7
    jobs = payload["jobs"]
    assert isinstance(jobs, list)
    assert len(jobs) == 2
    success_job = next(job for job in jobs if job["job"] == "alpha")
    assert success_job["total_runs"] == 1
    assert success_job["rows_affected_total"] == 10
    assert float(success_job["avg_duration_seconds"]) >= 0
    print("PASS")


if __name__ == "__main__":
    _self_test()