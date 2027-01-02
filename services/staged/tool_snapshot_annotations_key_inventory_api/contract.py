"""Acceptance self-test for the tool snapshot annotations key inventory API."""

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

    now = datetime.utcnow()
    session = TestingSession()
    session.add(
        McpToolListSnapshot(
            server_id="srv1",
            tool_name="read_file",
            annotations={"readOnlyHint": True, "destructiveHint": False},
            observed_at=now,
            read_date=now,
        )
    )
    session.add(
        McpToolListSnapshot(
            server_id="srv2",
            tool_name="list_files",
            annotations={"readOnlyHint": True},
            observed_at=now,
            read_date=now,
        )
    )
    session.add(
        McpToolListSnapshot(
            server_id="srv3",
            tool_name="write_file",
            annotations=None,
            observed_at=now,
            read_date=now,
        )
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
    response = client.get("/api/tools/annotations/key-inventory")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_rows"] == 3, body
    assert body["tools_with_annotations"] == 2, body

    keys = {item["key"]: item for item in body["keys"]}
    assert keys["readOnlyHint"]["count"] == 2, body
    assert keys["destructiveHint"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)