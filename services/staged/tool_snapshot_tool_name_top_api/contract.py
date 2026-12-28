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
                id=1,
                server_id="server-1",
                read_date="2024-01-01",
                tool_name="tool-alpha",
            ),
            McpToolListSnapshot(
                id=2,
                server_id="server-1",
                read_date="2024-01-02",
                tool_name="tool-alpha",
            ),
            McpToolListSnapshot(
                id=3,
                server_id="server-2",
                read_date="2024-01-03",
                tool_name="tool-alpha",
            ),
            McpToolListSnapshot(
                id=4,
                server_id="server-2",
                read_date="2024-01-04",
                tool_name="tool-alpha",
            ),
            McpToolListSnapshot(
                id=5,
                server_id="server-1",
                read_date="2024-01-05",
                tool_name="tool-beta",
            ),
            McpToolListSnapshot(
                id=6,
                server_id="server-2",
                read_date="2024-01-06",
                tool_name="tool-beta",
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
    r = c.get("/api/tool-snapshot/tool-name-top?limit=10")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 6, body
    assert body["tools"][0]["tool_name"] == "tool-alpha", body
    assert body["tools"][0]["count"] == 4, body
    assert body["tools"][0]["server_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)