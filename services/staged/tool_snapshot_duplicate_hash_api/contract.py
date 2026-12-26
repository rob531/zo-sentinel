"""Acceptance self-test for the duplicate tool hash API."""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="srv1",
                read_date=now,
                tool_name="alpha",
                tool_sha256="hash-duplicate",
            ),
            McpToolListSnapshot(
                server_id="srv2",
                read_date=now,
                tool_name="beta",
                tool_sha256="hash-duplicate",
            ),
            McpToolListSnapshot(
                server_id="srv3",
                read_date=now,
                tool_name="gamma",
                tool_sha256="hash-unique-1",
            ),
            McpToolListSnapshot(
                server_id="srv4",
                read_date=now,
                tool_name="delta",
                tool_sha256="hash-unique-2",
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
    response = client.get("/api/tools/duplicate-hash")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["duplicate_count"] == 1, body
    assert body["duplicate_hashes"][0]["occurrences"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)