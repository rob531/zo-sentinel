"""Acceptance self-test for the canonical identity drift API."""
from __future__ import annotations

import sys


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

    session = TestingSession()
    session.add(
        ServerIdentity(
            server_id="srv-1",
            base_key="base-1",
            identity_key="identity-1",
            identity_class="duplicate",
            canonical_server_id="canonical-1",
            rule="seed",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv-2",
            base_key="base-2",
            identity_key="identity-2",
            identity_class="duplicate",
            canonical_server_id="canonical-1",
            rule="seed",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv-3",
            base_key="base-3",
            identity_key="identity-3",
            identity_class="unique",
            canonical_server_id="srv-3",
            rule="seed",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv-4",
            base_key="base-4",
            identity_key="identity-4",
            identity_class="unique",
            canonical_server_id="srv-4",
            rule="seed",
        )
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/identity/canonical-drift")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_drifted_rows"] == 2, body
    classes = body["classes"]
    assert any(item["identity_class"] == "duplicate" for item in classes), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)