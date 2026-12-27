"""Acceptance self-test for the cadence job detail key API."""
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
            job="import",
            started_at=datetime(2024, 1, 1, 0, 0, 0),
            status="completed",
            detail={"rows": 10, "note": "ok"},
        )
    )
    session.add(
        CadenceJobRun(
            id=2,
            job="export",
            started_at=datetime(2024, 1, 1, 0, 1, 0),
            status="completed",
            detail={"rows": 20, "note": "done"},
        )
    )
    session.add(
        CadenceJobRun(
            id=3,
            job="cleanup",
            started_at=datetime(2024, 1, 1, 0, 2, 0),
            status="completed",
            detail=None,
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/cadence/detail-keys")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["runs_scanned"] == 3, body

    rows_key = next(key for key in body["keys"] if key["key"] == "rows")
    assert rows_key["count"] == 2, body
    assert set(rows_key["jobs"]) == {"import", "export"}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)