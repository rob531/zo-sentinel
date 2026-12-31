"""Acceptance self-test for the staged MCP tool snapshot annotations mix API."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="srv1",
                tool_name="read-tool-1",
                annotations={"readOnlyHint": True},
                observed_at=now - timedelta(days=1),
                read_date=now.date(),
                source="acceptance",
            ),
            McpToolListSnapshot(
                server_id="srv1",
                tool_name="write-tool-1",
                annotations={"destructiveHint": True},
                observed_at=now - timedelta(days=2),
                read_date=now.date(),
                source="acceptance",
            ),
            McpToolListSnapshot(
                server_id="srv2",
                tool_name="read-tool-2",
                annotations={"readOnlyHint": True},
                observed_at=now - timedelta(days=3),
                read_date=now.date(),
                source="acceptance",
            ),
            McpToolListSnapshot(
                server_id="srv2",
                tool_name="write-tool-2",
                annotations={"destructiveHint": True},
                observed_at=now - timedelta(days=4),
                read_date=now.date(),
                source="acceptance",
            ),
            McpToolListSnapshot(
                server_id="srv3",
                tool_name="write-tool-3",
                annotations={"destructiveHint": True},
                observed_at=now - timedelta(days=5),
                read_date=now.date(),
                source="acceptance",
            ),
            McpToolListSnapshot(
                server_id="srv3",
                tool_name="empty-tool-3",
                annotations=None,
                observed_at=now - timedelta(days=6),
                read_date=now.date(),
                source="acceptance",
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
    response = client.get("/api/tool-snapshot/annotations-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert "error" not in body, body
    assert body["empty_annotations"] == 1, body

    read_only = next(key for key in body["keys"] if key["key"] == "readOnlyHint")
    assert read_only["count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)