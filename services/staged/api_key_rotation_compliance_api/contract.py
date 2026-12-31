"""Acceptance self-test for the API key rotation compliance service."""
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
    from app.models import ApiKey, Base, Org, User

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    session = TestingSession()
    session.add_all(
        [
            Org(id=1, name="Rotation Org A", created_at=now),
            Org(id=2, name="Rotation Org B", created_at=now),
            Org(id=3, name="Rotation Org C", created_at=now),
            User(
                id=1,
                email="rotation-a@example.test",
                org_id=1,
                password_hash="test-password-hash-a",
                role="member",
                created_at=now,
            ),
            User(
                id=2,
                email="rotation-b@example.test",
                org_id=2,
                password_hash="test-password-hash-b",
                role="member",
                created_at=now,
            ),
            User(
                id=3,
                email="rotation-c@example.test",
                org_id=3,
                password_hash="test-password-hash-c",
                role="member",
                created_at=now,
            ),
            ApiKey(
                id=1,
                org_id=1,
                key_hash="rotation-test-hash-1",
                label="fresh-a",
                created_at=now - timedelta(days=10),
            ),
            ApiKey(
                id=2,
                org_id=1,
                key_hash="rotation-test-hash-2",
                label="aging-a",
                created_at=now - timedelta(days=45),
            ),
            ApiKey(
                id=3,
                org_id=1,
                key_hash="rotation-test-hash-3",
                label="stale-a",
                created_at=now - timedelta(days=120),
            ),
            ApiKey(
                id=4,
                org_id=1,
                key_hash="rotation-test-hash-4",
                label="overdue-a",
                created_at=now - timedelta(days=200),
            ),
            ApiKey(
                id=5,
                org_id=2,
                key_hash="rotation-test-hash-5",
                label="fresh-b",
                created_at=now - timedelta(days=5),
            ),
            ApiKey(
                id=6,
                org_id=3,
                key_hash="rotation-test-hash-6",
                label="aging-c",
                created_at=now - timedelta(days=60),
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

    client = TestClient(app)
    response = client.get("/api/keys/rotation-compliance")
    assert response.status_code == 200, "rotation-compliance endpoint returned non-200"

    body = response.json()
    orgs = body.get("orgs")
    assert isinstance(orgs, list), "response does not contain an orgs list"
    assert len(orgs) == 3, "expected three seeded organizations"

    bucket_names = ("fresh", "aging", "stale", "overdue")
    bucket_totals = {
        name: sum(int(org.get("buckets", {}).get(name, 0)) for org in orgs)
        for name in bucket_names
    }
    assert bucket_totals == {
        "fresh": 2,
        "aging": 2,
        "stale": 1,
        "overdue": 1,
    }, "unexpected rotation-age bucket totals"
    assert sum(bucket_totals.values()) == 6, "unexpected total bucket count"

    org_a = next(org for org in orgs if org.get("org_name") == "Rotation Org A")
    assert org_a.get("compliance_pct") == 50.0, "unexpected seeded-organization compliance"
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)