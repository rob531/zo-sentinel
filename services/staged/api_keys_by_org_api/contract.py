"""Acceptance self-test for the staged api_keys_by_org_api service."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import ApiKey, Base, Org

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    try:
        session.add_all(
            [
                Org(id="org-1", name="Organization One", created_at=now),
                Org(id="org-2", name="Organization Two", created_at=now),
                ApiKey(
                    id="key-1",
                    org_id="org-1",
                    key_hash="hash-key-1",
                    label="First key",
                    created_at=now,
                ),
                ApiKey(
                    id="key-2",
                    org_id="org-1",
                    key_hash="hash-key-2",
                    label="Second key",
                    created_at=now,
                ),
                ApiKey(
                    id="key-3",
                    org_id="org-1",
                    key_hash="hash-key-3",
                    label="Third key",
                    created_at=now,
                ),
                ApiKey(
                    id="key-4",
                    org_id="org-2",
                    key_hash="hash-key-4",
                    label="Fourth key",
                    created_at=now,
                ),
            ]
        )
        session.commit()
    finally:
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
        response = client.get("/api/api-keys/by-org")
        assert response.status_code == 200, response.text

        body = response.json()
        assert body["total_keys"] == 4, body
        assert len(body["by_org"]) == 2, body

        serialized = response.text
        for key_hash in ("hash-key-1", "hash-key-2", "hash-key-3", "hash-key-4"):
            assert key_hash not in serialized, serialized

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)