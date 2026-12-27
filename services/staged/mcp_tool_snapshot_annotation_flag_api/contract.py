"""Acceptance self-test for the MCP tool snapshot annotation flags API."""
from __future__ import annotations

import sys
from datetime import date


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
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="srv1",
                tool_name="read_tool",
                read_date=date(2024, 1, 1),
                annotations={"readOnlyHint": True},
            ),
            McpToolListSnapshot(
                server_id="srv2",
                tool_name="write_tool",
                read_date=date(2024, 1, 1),
                annotations={"destructiveHint": True},
            ),
            McpToolListSnapshot(
                server_id="srv3",
                tool_name="unannotated_tool",
                read_date=date(2024, 1, 1),
                annotations=None,
            ),
        ]
    )
    session.commit()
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
    response = client.get("/api/tool-snapshot/annotation-flags")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_rows"] == 3, body
    assert body["tools_with_annotations"] == 2, body
    assert body["servers_affected"] == 2, body

    flags = {item["flag"]: item for item in body["flags"]}
    assert flags["readOnlyHint"]["true_count"] == 1, body
    assert flags["destructiveHint"]["true_count"] == 1, body
    assert flags["readOnlyHint"]["present_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)