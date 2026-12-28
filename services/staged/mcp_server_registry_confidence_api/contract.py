"""Acceptance self-test for the MCP server registry confidence-bands API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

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
            McpServerRegistry(server_id="srv-confidence-01", confidence=0.1),
            McpServerRegistry(server_id="srv-confidence-02", confidence=0.5),
            McpServerRegistry(server_id="srv-confidence-03", confidence=0.9),
            McpServerRegistry(server_id="srv-confidence-04", confidence=None),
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

    response = TestClient(app).get("/api/registry/confidence-bands")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    assert body["scored"] == 3, body
    assert body["null_count"] == 1, body

    bands = body["bands"]
    assert len(bands) == 5, body
    assert bands[0]["count"] == 1, body
    assert [band["count"] for band in bands] == [1, 0, 1, 0, 1], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)