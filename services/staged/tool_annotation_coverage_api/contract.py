"""Acceptance self-test for the tool annotation coverage service."""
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
    from app.models import Base, McpServerRegistry, McpToolListSnapshot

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
        session.add(McpServerRegistry(server_id="srv1", name="Test server", risk_tier="LOW"))
        session.add_all(
            [
                McpToolListSnapshot(
                    server_id="srv1",
                    read_date=datetime.now(timezone.utc),
                    tool_name="annotated_one",
                    annotations={"readOnlyHint": True},
                ),
                McpToolListSnapshot(
                    server_id="srv1",
                    read_date=datetime.now(timezone.utc),
                    tool_name="annotated_two",
                    annotations={"destructiveHint": False},
                ),
                McpToolListSnapshot(
                    server_id="srv1",
                    read_date=datetime.now(timezone.utc),
                    tool_name="empty_annotations",
                    annotations={},
                ),
                McpToolListSnapshot(
                    server_id="srv1",
                    read_date=datetime.now(timezone.utc),
                    tool_name="missing_annotations",
                    annotations=None,
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/tools/annotation-coverage", params={"days": 30})
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert body["total_tools"] == 4, body
    assert body["annotated"] == 2, body
    assert body["unannotated"] == 2, body
    assert body["coverage_pct"] == 50.0, body
    assert any(server["server_id"] == "srv1" for server in body["by_server"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)