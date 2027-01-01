from __future__ import annotations

import sys


def run() -> bool:
    from datetime import date, datetime, timezone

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

    now = datetime.now(timezone.utc)
    today = date.today()

    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="srv1",
                tool_name="shared_tool",
                tool_sha256="abc123",
                observed_at=now,
                read_date=today,
            ),
            McpToolListSnapshot(
                server_id="srv2",
                tool_name="shared_tool",
                tool_sha256="abc123",
                observed_at=now,
                read_date=today,
            ),
            McpToolListSnapshot(
                server_id="srv3",
                tool_name="unique_tool",
                tool_sha256="unique456",
                observed_at=now,
                read_date=today,
            ),
        ]
    )
    session.commit()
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
    response = client.get("/api/tools/sha256-reuse")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["reused_sha_count"] == 1, body
    assert body["reused_tool_count"] == 1, body

    shared = next(
        entry for entry in body["series"] if entry["tool_sha256"] == "abc123"
    )
    assert shared["server_count"] == 2, body
    assert set(shared["servers"]) == {"srv1", "srv2"}, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)