from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone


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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    old = now - timedelta(days=2)
    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv1",
                read_date=now,
                tool_name="alpha",
                title="12345",
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv1",
                read_date=now,
                tool_name="beta",
                title="x" * 25,
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv1",
                read_date=now,
                tool_name="gamma",
                title="x" * 200,
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv1",
                read_date=now,
                tool_name="untitled",
                title=None,
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=5,
                server_id="srv1",
                read_date=old,
                tool_name="alpha",
                title="x" * 200,
                observed_at=old,
            ),
            McpToolListSnapshot(
                id=6,
                server_id="srv2",
                read_date=now,
                tool_name="delta",
                title="x" * 5,
                observed_at=now,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/tools/title-length")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["days"] == 30, body
    assert body["untitled"] == 1, body
    assert body["total_titles"] == 4, body
    assert sum(item["count"] for item in body["buckets"]) == 4, body
    assert body["min_len"] == 5, body
    assert body["max_len"] == 200, body
    assert body["avg_len"] == 58.75, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)