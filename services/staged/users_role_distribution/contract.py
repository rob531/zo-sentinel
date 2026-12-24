from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, Org, User

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(Org(id="org-1", name="Organization One"))
    session.add(Org(id="org-2", name="Organization Two"))
    session.add(
        User(
            id="user-1",
            org_id="org-1",
            email="one@example.com",
            password_hash="hash-1",
            role="admin",
        )
    )
    session.add(
        User(
            id="user-2",
            org_id="org-1",
            email="two@example.com",
            password_hash="hash-2",
            role="member",
        )
    )
    session.add(
        User(
            id="user-3",
            org_id="org-2",
            email="three@example.com",
            password_hash="hash-3",
            role="viewer",
        )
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
    response = client.get("/api/users/role-distribution")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 3, body
    assert len(body["roles"]) == 3, body
    assert sum(entry["count"] for entry in body["roles"]) == body["total"], body
    assert body["orgs"], body
    assert isinstance(body["orgs"][0]["by_role"], dict), body
    assert body["orgs"][0]["by_role"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)