"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.tool_snapshot_annotation_flag_mix_api.contract
"""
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

    s = TestingSession()
    s.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            read_date="2026-01-01",
            tool_name="read_tool",
            annotations={"readOnlyHint": True},
        )
    )
    s.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv1",
            read_date="2026-01-01",
            tool_name="write_tool",
            annotations={"readOnlyHint": False},
        )
    )
    s.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv2",
            read_date="2026-01-01",
            tool_name="extra_tool",
            annotations={"customHint": True},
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
    response = client.get("/api/tools/annotation-flags")
    assert response.status_code == 200, response.text
    body = response.json()

    flags = {entry["flag"]: entry for entry in body["flags"]}
    read_only = flags["readOnlyHint"]
    assert read_only["present"] == 2, body
    assert read_only["true"] == 1, body
    assert read_only["false"] == 1, body
    assert read_only["absent"] == 1, body
    assert body["tools_scored"] == 3, body
    assert body["snapshots"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)