"""Acceptance self-test for the unauthenticated-access kind profile API."""

from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpUnauthAccess

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add_all(
        [
            McpUnauthAccess(
                server_id="srv1",
                url="http://srv1.example",
                unauth_access="PUBLIC",
                source="scanner",
            ),
            McpUnauthAccess(
                server_id="srv2",
                url="http://srv2.example",
                unauth_access="PUBLIC",
                source="probe",
            ),
            McpUnauthAccess(
                server_id="srv3",
                url="http://srv3.example",
                unauth_access="LOCAL",
                source="scanner",
            ),
            McpUnauthAccess(
                server_id="srv4",
                url="http://srv4.example",
                unauth_access="NONE",
                source="registry",
            ),
        ]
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
    response = client.get("/api/unauth-access/kinds")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 4, body
    assert len(body["kinds"]) == 3, body
    assert any(kind["servers"] == 2 for kind in body["kinds"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)