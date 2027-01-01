"""Acceptance self-test for the unauth WWW-Authenticate crosstab API."""
from __future__ import annotations

import datetime as dt
import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading, McpUnauthAccess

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
        McpUnauthAccess(
            server_id="srv1",
            url="https://srv1.example.test",
            unauth_access="allowed",
            source="contract",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="srv2",
            url="https://srv2.example.test",
            unauth_access="blocked",
            source="contract",
        )
    )
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv1",
            read_date=dt.datetime.now(dt.timezone.utc),
            protocol_version="2024-11-05",
            www_auth='Basic realm="example"',
        )
    )
    session.add(
        McpHandshakeReading(
            id=2,
            server_id="srv2",
            read_date=dt.datetime.now(dt.timezone.utc),
            protocol_version="2024-11-05",
            www_auth="",
        )
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/access/unauth-www-auth-crosstab")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 2, body

    states = {cell["www_auth_state"] for cell in body["cells"]}
    assert "challenge_present" in states, body
    assert "no_challenge" in states, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)