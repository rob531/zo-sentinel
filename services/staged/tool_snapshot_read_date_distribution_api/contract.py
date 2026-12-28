"""Acceptance self-test for the tool snapshot read-date distribution API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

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
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    session = testing_session()
    session.add_all(
        [
            McpToolListSnapshot(
                read_date="2025-02-01",
                server_id="server-1",
                tool_name="alpha",
                source="contract-test",
                observed_at=datetime(2025, 2, 1, tzinfo=timezone.utc),
            ),
            McpToolListSnapshot(
                read_date="2025-02-01",
                server_id="server-2",
                tool_name="beta",
                source="contract-test",
                observed_at=datetime(2025, 2, 1, tzinfo=timezone.utc),
            ),
            McpToolListSnapshot(
                read_date="2025-01-01",
                server_id="server-3",
                tool_name="gamma",
                source="contract-test",
                observed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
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
    response = client.get("/api/tool-snapshot/read-date-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total"] == 3, body
    assert len(body["buckets"]) == 2, body
    assert body["buckets"][0]["read_date"] == "2025-02-01", body
    assert body["buckets"][0]["count"] == 2, body
    assert body["buckets"][1]["read_date"] == "2025-01-01", body
    assert body["buckets"][1]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)