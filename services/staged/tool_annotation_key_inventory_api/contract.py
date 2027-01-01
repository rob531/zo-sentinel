"""Acceptance self-test for the tool annotation key inventory API."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv-a",
            tool_name="read_tool",
            annotations={"readOnlyHint": True},
            read_date=datetime.utcnow(),
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-a",
            tool_name="write_tool",
            annotations={"readOnlyHint": False},
            read_date=datetime.utcnow(),
        )
    )
    session.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv-b",
            tool_name="delete_tool",
            annotations={"destructiveHint": True},
            read_date=datetime.utcnow(),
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
    response = client.get("/api/tools/annotation-keys")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_tool_rows"] == 3, body

    read_only = next(item for item in body["keys"] if item["key"] == "readOnlyHint")
    assert read_only["tool_rows"] == 2, body
    assert next(item for item in read_only["values"] if item["value"] is True)["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)