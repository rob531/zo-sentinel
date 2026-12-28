"""Acceptance self-test for the server identity class mix API."""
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
                identity_key="identity-key-1",
                identity_class="DUPLICATE",
                canonical_server_id="canonical-1",
                rule="rule-a",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-2",
                base_key="base-2",
                identity_key="identity-key-2",
                identity_class="DUPLICATE",
                canonical_server_id="canonical-1",
                rule="rule-a",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-3",
                base_key="base-3",
                identity_key="identity-key-3",
                identity_class="CLASS_B",
                canonical_server_id="canonical-2",
                rule="rule-b",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-4",
                base_key="base-4",
                identity_key="identity-key-4",
                identity_class="CLASS_B",
                canonical_server_id="canonical-3",
                rule="rule-b",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-5",
                base_key="base-5",
                identity_key="identity-key-5",
                identity_class="CLASS_C",
                canonical_server_id="canonical-4",
                rule="rule-c",
                set_at=now,
                updated_at=now,
            ),
            ServerIdentity(
                server_id="identity-6",
                base_key="base-6",
                identity_key="identity-key-6",
                identity_class="CLASS_C",
                canonical_server_id="canonical-5",
                rule="rule-c",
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
    response = client.get("/api/server-identity/identity-class-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["classes"]) == 3, body
    duplicate = next(
        item for item in body["classes"] if item["identity_class"] == "DUPLICATE"
    )
    assert duplicate["count"] == 2, body
    assert duplicate["distinct_servers"] == 1, body
    assert duplicate["distinct_identity_keys"] == 2, body
    assert len(body["rules"]) == 3, body
    assert body["days"] == 30, body
    assert body["rule_filter"] is None, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)