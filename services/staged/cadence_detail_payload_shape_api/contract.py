from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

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

    session = TestingSession()
    session.add(
        CadenceJobRun(
            id=1,
            job="alpha",
            status="succeeded",
            started_at=datetime(2024, 1, 1, 0, 0, 0),
            detail={"a": 1, "b": 2},
        )
    )
    session.add(
        CadenceJobRun(
            id=2,
            job="alpha",
            status="succeeded",
            started_at=datetime(2024, 1, 1, 0, 1, 0),
            detail=None,
        )
    )
    session.add(
        CadenceJobRun(
            id=3,
            job="beta",
            status="succeeded",
            started_at=datetime(2024, 1, 1, 0, 2, 0),
            detail=None,
        )
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/cadence/detail-payload-shape")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["jobs"]) == 2, body

    first_job = body["jobs"][0]
    assert first_job["job"] == "alpha", body
    assert first_job["runs"] == 2, body
    assert first_job["null_detail_runs"] == 1, body
    assert "a" in first_job["top_level_keys"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loud
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)