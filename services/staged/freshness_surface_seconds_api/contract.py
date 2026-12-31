from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, FreshnessStat

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        FreshnessStat(
            surface="fresh",
            payload={"seed": "fresh"},
            computed_at=now - timedelta(seconds=10),
            compute_seconds=1.0,
        )
    )
    s.add(
        FreshnessStat(
            surface="stale",
            payload={"seed": "stale"},
            computed_at=now - timedelta(seconds=3601),
            compute_seconds=99.5,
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
    r = c.get("/api/freshness/surfaces")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["count"] == 2, body

    surfaces = {item["surface"]: item for item in body["surfaces"]}
    assert surfaces["stale"]["stale"] is True, body
    assert surfaces["fresh"]["stale"] is False, body
    assert all(item["mean_compute_seconds"] >= 0 for item in body["surfaces"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)