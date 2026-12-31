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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    observed_at = datetime.now(timezone.utc)
    s = TestingSession()
    s.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            read_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
            tool_name="read_file",
            title="Read file",
            description="Reads a file",
            param_names=["path"],
            annotations={"readOnlyHint": True},
            tool_sha256="sha256-read-file",
            source="acceptance",
            observed_at=observed_at,
        )
    )
    s.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv2",
            read_date=datetime(2025, 1, 2, tzinfo=timezone.utc),
            tool_name="delete_file",
            title="Delete file",
            description="Deletes a file",
            param_names=[],
            annotations={"readOnlyHint": False, "destructiveHint": True},
            tool_sha256="sha256-delete-file",
            source="acceptance",
            observed_at=observed_at,
        )
    )
    s.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv1",
            read_date=datetime(2025, 1, 3, tzinfo=timezone.utc),
            tool_name="list_files",
            title="List files",
            description="Lists files",
            param_names=["directory"],
            annotations=None,
            tool_sha256="sha256-list-files",
            source="acceptance",
            observed_at=observed_at,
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
    response = client.get("/api/tool-snapshots/annotation-key-mix")
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["annotation_keys"]) == 2, body
    assert body["rows_without_annotations"] == 1, body
    assert body["rows_with_annotations"] == 2, body
    assert body["rows_with_empty_params"] == 1, body

    keys = {item["key"]: item for item in body["annotation_keys"]}
    assert keys["readOnlyHint"]["tool_rows"] == 2, body
    assert keys["readOnlyHint"]["distinct_servers"] == 2, body
    assert keys["destructiveHint"]["tool_rows"] == 1, body
    assert keys["destructiveHint"]["distinct_servers"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)