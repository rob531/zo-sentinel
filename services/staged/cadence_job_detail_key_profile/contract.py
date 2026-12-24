"""Acceptance self-test for the cadence job detail key profile service."""

from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import CadenceJobRun

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CadenceJobRun.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    started_at = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        CadenceJobRun(
            id=1,
            job="job-one",
            status="success",
            started_at=started_at,
            finished_at=started_at,
            rows_affected=1,
            detail={"rows": 1},
        )
    )
    s.add(
        CadenceJobRun(
            id=2,
            job="job-two",
            status="success",
            started_at=started_at,
            finished_at=started_at,
            rows_affected=2,
            detail={"rows": 2},
        )
    )
    s.add(
        CadenceJobRun(
            id=3,
            job="job-three",
            status="success",
            started_at=started_at,
            finished_at=started_at,
            rows_affected=1,
            detail={"other": 3},
        )
    )
    s.add(
        CadenceJobRun(
            id=4,
            job="job-four",
            status="success",
            started_at=started_at,
            finished_at=started_at,
            rows_affected=0,
            detail=None,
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

    c = TestClient(app)
    r = c.get("/api/profile/cadence-detail-keys")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_runs"] == 4, body
    assert body["non_object_detail"] == 1, body
    rows_key = next(item for item in body["keys"] if item["key"] == "rows")
    assert rows_key["count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)