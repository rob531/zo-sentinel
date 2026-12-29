"""Acceptance self-test for the users_clerk_sync_mix_api service."""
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
    from app.models import Base, Org, User

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(Org(id=1, name="Test Org"))
    session.add_all(
        [
            User(
                id=1,
                email="one@example.test",
                org_id=1,
                password_hash="hash-1",
                role="admin",
                created_at=datetime(2024, 1, 1),
                clerk_id="clerk-1",
                clerk_synced_via="api",
                clerk_created_at=datetime(2024, 1, 1),
            ),
            User(
                id=2,
                email="two@example.test",
                org_id=1,
                password_hash="hash-2",
                role="member",
                created_at=datetime(2024, 1, 2),
                clerk_id=None,
                clerk_synced_via=None,
                clerk_created_at=None,
            ),
            User(
                id=3,
                email="three@example.test",
                org_id=1,
                password_hash="hash-3",
                role="member",
                created_at=datetime(2024, 1, 3),
                clerk_id="clerk-3",
                clerk_synced_via="webhook",
                clerk_created_at=datetime(2024, 1, 4),
            ),
            User(
                id=4,
                email="four@example.test",
                org_id=1,
                password_hash="hash-4",
                role="admin",
                created_at=datetime(2024, 1, 4),
                clerk_id="clerk-4",
                clerk_synced_via="webhook",
                clerk_created_at=datetime(2024, 1, 4),
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(that_app)
    response = client.get("/api/users/clerk-sync-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_users"] == 4, body
    assert len(body["roles"]) == 2, body
    assert body["missing_clerk_id"] == 1, body
    assert body["clerk_after_created_at"] == 1, body
    assert body["missing_clerk_created_at"] == 1, body

    role_counts = {item["role"]: item["count"] for item in body["roles"]}
    assert role_counts == {"admin": 2, "member": 2}, body

    source_counts = {item["source"]: item["count"] for item in body["synced_via"]}
    assert source_counts == {"api": 1, "none": 1, "webhook": 2}, body

    assert "one@example.test" not in response.text
    assert "hash-1" not in response.text
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)