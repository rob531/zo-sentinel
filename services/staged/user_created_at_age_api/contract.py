"""Acceptance self-test for the user_created_at_age_api service."""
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
    from app.models import Base, Org, User

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(Org(id="org-1", name="Test Organization"))

    now = datetime.utcnow()
    users = [
        User(
            id="user-1",
            email="user-1@example.com",
            org_id="org-1",
            password_hash="hash-1",
            role="member",
            created_at=now - timedelta(days=1),
        ),
        User(
            id="user-2",
            email="user-2@example.com",
            org_id="org-1",
            password_hash="hash-2",
            role="member",
            created_at=now - timedelta(days=10),
        ),
        User(
            id="user-3",
            email="user-3@example.com",
            org_id="org-1",
            password_hash="hash-3",
            role="admin",
            created_at=now - timedelta(days=40),
        ),
        User(
            id="user-4",
            email="user-4@example.com",
            org_id="org-1",
            password_hash="hash-4",
            role="member",
            created_at=now - timedelta(days=100),
        ),
        User(
            id="user-5",
            email="user-5@example.com",
            org_id="missing-org",
            password_hash="hash-5",
            role="member",
            created_at=now - timedelta(days=400),
        ),
    ]
    session.add_all(users)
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
    response = client.get("/api/users/created-age")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_users"] == 5, body
    assert body["orphan_users"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)