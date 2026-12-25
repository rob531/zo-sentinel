"""contract.py -- acceptance self-test for handshake_tool_count_distribution_api."""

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
    from app.models import Base, McpHandshakeReading

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    testing_session = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = testing_session()
    now = datetime.now(timezone.utc)
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                read_date=now,
                server_id="srv1",
                tool_count=0,
                observed_at=now,
            ),
            McpHandshakeReading(
                id=2,
                read_date=now,
                server_id="srv2",
                tool_count=3,
                observed_at=now,
            ),
            McpHandshakeReading(
                id=3,
                read_date=now,
                server_id="srv3",
                tool_count=7,
                observed_at=now,
            ),
            McpHandshakeReading(
                id=4,
                read_date=now,
                server_id="srv4",
                tool_count=12,
                observed_at=now,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/handshake/tool-count-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["bucket_size"] == 5, body
    assert body["total_servers"] == 4, body
    assert body["unscored"] == 0, body

    buckets = body["buckets"]
    assert isinstance(buckets, list), body
    assert sum(item["server_count"] for item in buckets) == 4, body

    covered = []
    for item in buckets:
        start, end = (int(part) for part in item["bucket"].split("-"))
        covered.extend(range(start, end + 1))

    for tool_count in (0, 3, 7, 12):
        assert tool_count in covered, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)