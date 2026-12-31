"""Acceptance self-test for the user provisioning state API."""
from __future__ import annotations

import sys
import uuid


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, Org, User

    from .router import router

    def column_value(column, number: int, text: str):
        python_type = column.type.python_type
        if python_type is int:
            return number
        if python_type is uuid.UUID:
            return uuid.UUID(text)
        return text

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    org_id_text = "00000000-0000-0000-0000-000000000010"
    session.add(
        Org(
            id=column_value(Org.__table__.c.id, 1, org_id_text),
            name="Contract Org",
        )
    )

    for number, role, clerk_id, synced_via in (
        (1, "admin", "clerk_1", "clerk_webhook"),
        (2, "member", None, None),
        (3, "member", "clerk_3", "manual"),
    ):
        id_text = f"00000000-0000-0000-0000-00000000010{number}"
        session.add(
            User(
                id=column_value(User.__table__.c.id, number, id_text),
                org_id=column_value(User.__table__.c.org_id, 1, org_id_text),
                role=role,
                clerk_id=clerk_id,
                clerk_synced_via=synced_via,
                email=f"user{number}@example.test",
                password_hash=f"contract-hash-{number}",
            )
        )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    response = TestClient(app).get("/api/users/provisioning-state")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_users"] == 3, body
    assert body["users_missing_clerk_id"] == 1, body
    assert "clerk_webhook" in body["by_sync_via"], body
    assert body["by_sync_via"]["clerk_webhook"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)