from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.utcnow()
    s = TestingSession()
    s.add_all(
        [
            McpHandshakeReading(
                id=1,
                read_date=now,
                server_id="srv1",
                server_name="A",
                observed_at=now,
                tool_count=3,
                tools_sha256="digest-a",
            ),
            McpHandshakeReading(
                id=2,
                read_date=now,
                server_id="srv2",
                server_name="B",
                observed_at=now,
                tool_count=4,
                tools_sha256="digest-b",
            ),
            McpHandshakeReading(
                id=3,
                read_date=now,
                server_id="srv3",
                server_name="C",
                observed_at=now,
                tool_count=5,
                tools_sha256="digest-c",
            ),
            McpHandshakeReading(
                id=4,
                read_date=now,
                server_id="srv4",
                server_name="D",
                observed_at=now,
                tool_count=2,
                tools_sha256=None,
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
    r = c.get("/api/handshake/tools-digest-coverage")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["days"] == 90, body
    assert body["total_rows"] == 4, body
    assert body["rows_with_digest"] == 3, body
    assert body["rows_without_digest"] == 1, body
    assert body["distinct_digests"] == 3, body
    assert body["coverage_pct"] == 75.0, body
    assert len(body["top_digests"]) == 3, body
    assert sum(item["occurrences"] for item in body["top_digests"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)