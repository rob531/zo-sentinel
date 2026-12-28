"""Acceptance self-test for the tool hash cross-server reuse API."""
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
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="server_a",
                tool_name="search",
                tool_sha256="t1",
                read_date="2024-01-01",
            ),
            McpToolListSnapshot(
                server_id="server_a",
                tool_name="search",
                tool_sha256="t1",
                read_date="2024-01-02",
            ),
            McpToolListSnapshot(
                server_id="server_b",
                tool_name="search",
                tool_sha256="t1",
                read_date="2024-01-03",
            ),
            McpToolListSnapshot(
                server_id="server_c",
                tool_name="other",
                tool_sha256="t2",
                read_date="2024-01-04",
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/tools/cross-server-hash-reuse")
    assert response.status_code == 200, response.text

    body = response.json()
    assert len(body["reused"]) == 1, body
    assert body["reused"][0]["tool_sha256"] == "t1", body
    assert body["reused"][0]["server_count"] == 2, body
    assert body["total_reused"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)