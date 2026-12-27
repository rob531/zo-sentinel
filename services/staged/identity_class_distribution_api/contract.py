"""Acceptance self-test for the identity class distribution API."""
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
    from app.models import Base, ServerIdentity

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
    session.add_all(
        [
            ServerIdentity(
                server_id="identity-1",
                base_key="base-1",
                identity_key="identity-1",
                identity_class="official",
                canonical_server_id="canonical-1",
                rule="verified-publisher",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-2",
                base_key="base-2",
                identity_key="identity-2",
                identity_class="official",
                canonical_server_id="canonical-1",
                rule="verified-publisher",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-3",
                base_key="base-3",
                identity_key="identity-3",
                identity_class="community",
                canonical_server_id="canonical-2",
                rule="community-package",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-4",
                base_key="base-4",
                identity_key="identity-4",
                identity_class="partner",
                canonical_server_id="canonical-3",
                rule="partner-registration",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-5",
                base_key="base-5",
                identity_key="identity-5",
                identity_class="",
                canonical_server_id="canonical-4",
                rule="awaiting-classification",
                set_at=now,
                updated_at=now,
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
    response = client.get("/api/identity/class-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 5, body
    assert sum(item["servers"] for item in body["by_class"]) == body["total_servers"], body
    assert body["unclassified"] == 1, body
    assert body["recent_set_at"], body
    assert all(isinstance(value, str) for value in body["recent_set_at"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)