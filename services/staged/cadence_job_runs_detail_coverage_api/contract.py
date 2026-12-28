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
    from app.models import Base, CadenceJobRun

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            CadenceJobRun(
                job="job-one",
                status="success",
                started_at=now,
                detail={"records": 3},
            ),
            CadenceJobRun(
                job="job-one",
                status="success",
                started_at=now,
                detail={"records": 5},
            ),
            CadenceJobRun(
                job="job-two",
                status="success",
                started_at=now,
                detail=None,
            ),
            CadenceJobRun(
                job="job-three",
                status="failed",
                started_at=now,
                detail=None,
            ),
        ]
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
    response = client.get("/api/cadence/detail-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    assert body["with_detail"] == 2, body
    assert body["without_detail"] == 2, body
    assert body["coverage_pct"] == 50.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)