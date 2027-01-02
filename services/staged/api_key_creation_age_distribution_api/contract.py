"""Acceptance self-test for api_key_creation_age_distribution_api."""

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
    from app.models import ApiKey

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ApiKey.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            ApiKey(
                id=1,
                org_id=1,
                label="one",
                key_hash="hash-one",
                created_at=now - timedelta(days=1),
            ),
            ApiKey(
                id=2,
                org_id=1,
                label="two",
                key_hash="hash-two",
                created_at=now - timedelta(days=15),
            ),
            ApiKey(
                id=3,
                org_id=1,
                label="",
                key_hash="hash-three",
                created_at=now - timedelta(days=60),
            ),
            ApiKey(
                id=4,
                org_id=1,
                label="four",
                key_hash="hash-four",
                created_at=now - timedelta(days=400),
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
    response = client.get("/api/keys/age-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 4, body
    assert "bands" in body, body
    assert sum(band["count"] for band in body["bands"]) == body["total"], body

    def contains_key_hash(value):
        if isinstance(value, dict):
            return "key_hash" in value or any(
                contains_key_hash(item) for item in value.values()
            )
        if isinstance(value, list):
            return any(contains_key_hash(item) for item in value)
        return False

    assert not contains_key_hash(body), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)