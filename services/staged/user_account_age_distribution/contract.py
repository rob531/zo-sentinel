"""Acceptance self-test for the user account age distribution service."""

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
    try:
        session.add(Org(id=1, name="Test Organization"))
        now = datetime.utcnow()
        session.add_all(
            [
                User(
                    id=1,
                    email="admin@example.com",
                    org_id=1,
                    password_hash="test",
                    role="admin",
                    created_at=now - timedelta(days=10),
                ),
                User(
                    id=2,
                    email="analyst@example.com",
                    org_id=1,
                    password_hash="test",
                    role="analyst",
                    created_at=now - timedelta(days=90),
                ),
                User(
                    id=3,
                    email="older@example.com",
                    org_id=1,
                    password_hash="test",
                    role="admin",
                    created_at=now - timedelta(days=400),
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    with TestClient(app) as client:
        response = client.get("/api/users/account-age?months=24")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["months"] == 24, body
        assert body["total"] == 3, body

        buckets = {item["bucket"]: item for item in body["buckets"]}
        assert "0-1mo" in buckets, body
        assert "12-24mo" in buckets, body
        assert buckets["0-1mo"]["count"] == 1, body
        assert buckets["12-24mo"]["count"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)