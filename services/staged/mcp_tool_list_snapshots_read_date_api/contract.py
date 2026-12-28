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
    s.add_all(
        [
            McpToolListSnapshot(
                server_id="srv1",
                read_date="2025-01-01",
                tool_name="tool_a",
            ),
            McpToolListSnapshot(
                server_id="srv2",
                read_date="2025-01-01",
                tool_name="tool_b",
            ),
            McpToolListSnapshot(
                server_id="srv3",
                read_date="2025-01-02",
                tool_name="tool_c",
            ),
            McpToolListSnapshot(
                server_id="srv1",
                read_date="2025-01-02",
                tool_name="tool_d",
            ),
            McpToolListSnapshot(
                server_id="srv2",
                read_date="2025-01-02",
                tool_name="tool_e",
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

    c = TestClient(app)
    r = c.get("/api/mcp/tool-list-snapshots/read-date")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 5, body
    assert body["servers"] == 3, body
    assert body["newest_read_date"] == "2025-01-02", body
    assert body["oldest_read_date"] == "2025-01-01", body
    assert len(body["series"]) == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)