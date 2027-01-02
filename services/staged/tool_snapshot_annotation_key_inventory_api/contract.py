"""Acceptance self-test for tool_snapshot_annotation_key_inventory_api."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            tool_name="read_file",
            read_date="2025-01-01",
            annotations={"readOnlyHint": True, "destructiveHint": False},
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv2",
            tool_name="list_directory",
            read_date="2025-01-02",
            annotations={"readOnlyHint": True},
        )
    )
    session.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv3",
            tool_name="delete_file",
            read_date="2025-01-03",
            annotations={"destructiveHint": True},
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(that_app)
    response = client.get("/api/tools/annotation-keys")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 3, body
    assert isinstance(body["keys"], list), body

    by_key = {entry["key"]: entry for entry in body["keys"]}
    assert "readOnlyHint" in by_key, body
    assert "destructiveHint" in by_key, body
    assert by_key["readOnlyHint"]["row_count"] == 2, body
    assert by_key["destructiveHint"]["row_count"] == 2, body
    assert by_key["readOnlyHint"]["server_count"] == 2, body
    assert by_key["destructiveHint"]["server_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)