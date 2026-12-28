"""Acceptance self-test for the MCP tool snapshot SHA duplicate API."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    try:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpToolListSnapshot(
                    server_id="srv1",
                    read_date=now,
                    tool_name="tool-a",
                    description="first shared description",
                    tool_sha256="sha-a",
                ),
                McpToolListSnapshot(
                    server_id="srv2",
                    read_date=now,
                    tool_name="tool-a-copy",
                    description="second shared description",
                    tool_sha256="sha-a",
                ),
                McpToolListSnapshot(
                    server_id="srv1",
                    read_date=now,
                    tool_name="tool-b",
                    description="distinct description",
                    tool_sha256="sha-b",
                ),
                McpToolListSnapshot(
                    server_id="srv3",
                    read_date=now,
                    tool_name="tool-c",
                    description="another distinct description",
                    tool_sha256="sha-c",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/tool-snapshots/sha-duplicates")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body
    assert body["duplicate_groups"] == 1, body
    assert body["duplicate_rows"] == 2, body
    assert body["groups"][0]["occurrences"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)