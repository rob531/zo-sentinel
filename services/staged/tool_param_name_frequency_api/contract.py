"""Acceptance self-test for the tool parameter-name frequency API."""

from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            read_date=datetime.now(),
            tool_name="search",
            param_names=["query", "limit"],
            annotations={},
            source="test",
            observed_at=datetime.now(),
        )
    )
    s.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv2",
            read_date=datetime.now(),
            tool_name="search",
            param_names=["query", "offset"],
            annotations={},
            source="test",
            observed_at=datetime.now(),
        )
    )
    s.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv3",
            read_date=datetime.now(),
            tool_name="health",
            param_names=[],
            annotations={},
            source="test",
            observed_at=datetime.now(),
        )
    )
    s.commit()
    s.close()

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
    response = client.get("/api/tools/param-name-frequency", params={"limit": 10})
    assert response.status_code == 200, response.text

    body = response.json()
    names = {item["name"]: item for item in body["names"]}
    assert names["query"]["count"] == 2, body
    assert names["query"]["server_count"] == 2, body
    assert body["total_params"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)