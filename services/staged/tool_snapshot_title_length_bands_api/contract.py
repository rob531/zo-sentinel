"""Acceptance self-test for the tool snapshot title-length bands API."""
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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        session.add_all(
            [
                McpToolListSnapshot(
                    server_id="contract-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="empty-title",
                    title="",
                    description="",
                ),
                McpToolListSnapshot(
                    server_id="contract-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="ten-character-title",
                    title="a" * 10,
                    description="description 1",
                ),
                McpToolListSnapshot(
                    server_id="contract-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="thirty-character-title",
                    title="b" * 30,
                    description="description 2",
                ),
                McpToolListSnapshot(
                    server_id="contract-server",
                    read_date=datetime.now(timezone.utc),
                    tool_name="long-title",
                    title="c" * 200,
                    description="description 3",
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/tool-snapshots/title-length-bands")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 4, body

    bands = {entry["band"]: entry["count"] for entry in body["title_bands"]}
    assert bands.get("empty") == 1, body
    assert body["empty_description_rows"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)