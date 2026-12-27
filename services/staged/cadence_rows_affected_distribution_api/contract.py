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
    session.add_all(
        [
            CadenceJobRun(
                id=1,
                job="seed-0",
                status="completed",
                started_at=datetime.now(timezone.utc),
                rows_affected=0,
            ),
            CadenceJobRun(
                id=2,
                job="seed-5",
                status="completed",
                started_at=datetime.now(timezone.utc),
                rows_affected=5,
            ),
            CadenceJobRun(
                id=3,
                job="seed-500",
                status="completed",
                started_at=datetime.now(timezone.utc),
                rows_affected=500,
            ),
            CadenceJobRun(
                id=4,
                job="seed-null",
                status="completed",
                started_at=datetime.now(timezone.utc),
                rows_affected=None,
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
    response = client.get("/api/cadence/rows-affected-distribution")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["banded"] == 3, body
    assert body["bands"][1]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)