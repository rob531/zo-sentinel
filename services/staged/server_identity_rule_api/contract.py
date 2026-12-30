"""Acceptance self-test for the server identity rule API."""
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
    session.add_all(
        [
            ServerIdentity(
                server_id="server-1",
                base_key="npm:example",
                identity_key="example",
                identity_class="package",
                canonical_server_id="canonical-1",
                rule="npm_name",
            ),
            ServerIdentity(
                server_id="server-2",
                base_key="npm:other",
                identity_key="other",
                identity_class="package",
                canonical_server_id="canonical-2",
                rule="npm_name",
            ),
            ServerIdentity(
                server_id="server-3",
                base_key="pypi:example",
                identity_key="example",
                identity_class="package",
                canonical_server_id="canonical-3",
                rule="pypi_name",
            ),
            ServerIdentity(
                server_id="server-4",
                base_key="url:example.test",
                identity_key="example.test",
                identity_class="host",
                canonical_server_id="canonical-4",
                rule="url_host",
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

    response = TestClient(app).get("/api/server-identity/rules")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["distinct_rules"] == 3, body
    assert body["total"] == 4, body
    assert len(body["rules"]) == 3, body
    assert [item["rule"] for item in body["rules"]] == [
        "npm_name",
        "pypi_name",
        "url_host",
    ], body
    assert [item["servers"] for item in body["rules"]] == [2, 1, 1], body
    assert all("share" in item for item in body["rules"]), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)