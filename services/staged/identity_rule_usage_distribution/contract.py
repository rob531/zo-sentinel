"""Acceptance self-test for the identity rule usage distribution service."""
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
    try:
        session.add_all(
            [
                ServerIdentity(
                    server_id="srv-a",
                    base_key="base-a",
                    identity_key="identity-a",
                    identity_class="package",
                    canonical_server_id="canon-1",
                    rule="name_match",
                ),
                ServerIdentity(
                    server_id="srv-b",
                    base_key="base-b",
                    identity_key="identity-b",
                    identity_class="package",
                    canonical_server_id="canon-1",
                    rule="name_match",
                ),
                ServerIdentity(
                    server_id="srv-c",
                    base_key="base-c",
                    identity_key="identity-c",
                    identity_class="package",
                    canonical_server_id="srv-c",
                    rule="url_match",
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/identity/rule-usage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert body["canonical_groups"] == 1, body
    assert body["aliased_servers"] == 2, body
    assert any(
        item["rule"] == "name_match" and item["count"] == 2
        for item in body["rules"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)