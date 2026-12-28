from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import ApiKey, Base

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    s = TestingSession()
    s.add_all(
        [
            ApiKey(
                id="key-recent",
                org_id="org-test",
                key_hash="hash-recent",
                label="recent",
                created_at=now - timedelta(hours=1),
            ),
            ApiKey(
                id="key-ten-days",
                org_id="org-test",
                key_hash="hash-ten-days",
                label="ten-days",
                created_at=now - timedelta(days=10),
            ),
            ApiKey(
                id="key-old",
                org_id="org-test",
                key_hash="hash-old",
                label="old",
                created_at=now - timedelta(days=400),
            ),
        ]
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

    client = TestClient(app)
    response = client.get("/api/api-keys/created-recency")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body

    buckets = {entry["bucket"]: entry["count"] for entry in body["buckets"]}
    assert buckets["24h"] == 1, body
    assert buckets["older"] == 1, body
    assert "key_hash" not in body, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)