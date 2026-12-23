from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, CadenceJobRun

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)

    def recent_at(hour: int) -> datetime:
        value = now.replace(hour=hour, minute=10, second=0, microsecond=0)
        if value > now:
            value -= timedelta(days=1)
        return value

    s = TestingSession()
    s.add(
        CadenceJobRun(
            id=1,
            job="alpha",
            status="success",
            started_at=recent_at(3),
            finished_at=recent_at(3) + timedelta(minutes=5),
            rows_affected=10,
            detail="seeded",
        )
    )
    s.add(
        CadenceJobRun(
            id=2,
            job="alpha",
            status="failed",
            started_at=recent_at(3) + timedelta(minutes=30),
            finished_at=recent_at(3) + timedelta(minutes=31),
            rows_affected=0,
            detail="seeded",
        )
    )
    s.add(
        CadenceJobRun(
            id=3,
            job="beta",
            status="success",
            started_at=recent_at(14),
            finished_at=recent_at(14) + timedelta(minutes=5),
            rows_affected=20,
            detail="seeded",
        )
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    with TestClient(app) as client:
        response = client.get("/api/cadence/job-start-hour-histogram?days=7")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["days"] == 7, body
    assert len(body["hours"]) == 24, body

    counts = {entry["hour"]: entry["count"] for entry in body["hours"]}
    assert counts[3] == 2, body
    assert counts[14] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)