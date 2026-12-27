"""Acceptance self-test for the staged org directory API."""
from __future__ import annotations

import sys
from datetime import datetime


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            Org(
                id=101,
                name="Acme",
                created_at=datetime(2024, 1, 1),
            ),
            Org(
                id=102,
                name="Beta",
                created_at=datetime(2024, 1, 2),
            ),
            Org(
                id=103,
                name="Gamma",
                created_at=datetime(2024, 1, 3),
            ),
            User(
                id=201,
                org_id=101,
                role="admin",
                email="admin@example.test",
                password_hash="test-hash",
                created_at=datetime(2024, 2, 1),
            ),
            User(
                id=202,
                org_id=101,
                role="member",
                email="member1@example.test",
                password_hash="test-hash",
                created_at=datetime(2024, 2, 2),
            ),
            User(
                id=203,
                org_id=101,
                role="member",
                email="member2@example.test",
                password_hash="test-hash",
                created_at=datetime(2024, 2, 3),
            ),
            User(
                id=204,
                org_id=102,
                role="viewer",
                email="viewer@example.test",
                password_hash="test-hash",
                created_at=datetime(2024, 2, 4),
            ),
            User(
                id=205,
                org_id=103,
                role="member",
                email="gamma-member@example.test",
                password_hash="test-hash",
                created_at=datetime(2024, 2, 5),
            ),
        ]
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

    with TestClient(app) as client:
        response = client.get("/api/orgs/directory")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_orgs"] == 3, body

    orgs = body["orgs"]
    assert len(orgs) == 3, body
    assert orgs[0]["org_id"] == 101, body
    assert orgs[0]["member_count"] == 3, body
    assert orgs[0]["role_counts"]["admin"] == 1, body
    assert orgs[0]["role_counts"]["member"] == 2, body
    assert orgs[1]["org_id"] == 102, body
    assert orgs[1]["member_count"] == 1, body
    assert orgs[2]["org_id"] == 103, body
    assert orgs[2]["member_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)