"""Acceptance self-test for the api_key_never_used_api service.

Run: python -m services.staged.api_key_never_used_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import ApiKey, Org

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    ApiKey.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow().replace(microsecond=0)
    session = TestingSession()
    session.add(Org(id=1, name="Contract Org"))
    session.add_all(
        [
            ApiKey(
                id=1,
                org_id=1,
                key_hash="contract-key-hash-1",
                label="recent-one",
                created_at=now - timedelta(days=1),
            ),
            ApiKey(
                id=2,
                org_id=1,
                key_hash="contract-key-hash-2",
                label="recent-two",
                created_at=now - timedelta(days=2),
            ),
            ApiKey(
                id=3,
                org_id=1,
                key_hash="contract-key-hash-3",
                label="old",
                created_at=now - timedelta(days=10),
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/orgs/1/api-keys/unused")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["org_id"] == 1, body
    assert body["total_keys"] == 3, body
    assert body["unused_keys"] >= 1, body
    assert isinstance(body["keys"], list), body
    assert body["keys"], body
    assert all("age_days" in key for key in body["keys"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)