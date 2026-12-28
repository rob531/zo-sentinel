"""Acceptance self-test for the tool snapshot annotation mix service."""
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
            McpToolListSnapshot(
                id=1,
                server_id="srv1",
                tool_name="read_tool",
                read_date=datetime(2024, 1, 1),
                observed_at=datetime(2024, 1, 1),
                annotations={"readOnlyHint": True, "title": "Read tool"},
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv1",
                tool_name="write_tool",
                read_date=datetime(2024, 1, 1),
                observed_at=datetime(2024, 1, 1),
                annotations={"destructiveHint": True},
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv2",
                tool_name="unannotated_tool",
                read_date=datetime(2024, 1, 1),
                observed_at=datetime(2024, 1, 1),
                annotations=None,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv2",
                tool_name="empty_annotations_tool",
                read_date=datetime(2024, 1, 1),
                observed_at=datetime(2024, 1, 1),
                annotations={},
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
    response = client.get("/api/tools/annotation-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_tools"] == 4, body
    assert any(item["count"] > 0 for item in body["keys"]), body
    assert body["read_only"] + body["destructive"] <= body["total_tools"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)