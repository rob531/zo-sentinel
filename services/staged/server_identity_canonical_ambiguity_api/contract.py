"""Acceptance self-test for the server identity canonical ambiguity API."""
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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(
        ServerIdentity(
            server_id="srv-shared-a",
            base_key="shared-base",
            identity_key="shared-a",
            identity_class="official",
            canonical_server_id="canonical-shared",
            rule="canonical-match",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv-shared-b",
            base_key="shared-base",
            identity_key="shared-b",
            identity_class="mirror",
            canonical_server_id="canonical-shared",
            rule="canonical-match",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv-unique",
            base_key="unique-base",
            identity_key="unique",
            identity_class="official",
            canonical_server_id="canonical-unique",
            rule="canonical-match",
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

    client = TestClient(app)
    response = client.get("/api/server-identity/canonical-ambiguity")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["ambiguous_count"] == 1, body
    assert len(body["groups"]) == 1, body
    assert body["groups"][0]["member_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)