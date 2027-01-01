"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run: python -m services.staged.tool_snapshot_duplicate_sha_api.contract
"""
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
    from app.models import Base, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    read_date = datetime(2025, 1, 1, 12, 0, 0)
    s = TestingSession()
    s.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="server-a",
                tool_name="tool_one",
                tool_sha256="sha_aaa",
                read_date=read_date,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-b",
                tool_name="tool_two",
                tool_sha256="sha_aaa",
                read_date=read_date,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-c",
                tool_name="tool_three",
                tool_sha256="sha_bbb",
                read_date=read_date,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="server-d",
                tool_name="tool_four",
                tool_sha256="sha_ccc",
                read_date=read_date,
            ),
        ]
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
    response = client.get("/api/tools/snapshot/duplicate-sha")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_duplicate_shas"] == 1, body
    assert body["duplicates"][0]["occurrences"] == 2, body
    assert body["duplicates"][0]["distinct_servers"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)