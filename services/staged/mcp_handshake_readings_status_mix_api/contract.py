"""Acceptance self-test for mcp_handshake_readings_status_mix_api."""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpHandshakeReading

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    observed_at = datetime(2025, 1, 1, 12, 0, 0)
    rows = [
        (1, "srv-alpha-1", "alpha", 200, 200),
        (2, "srv-alpha-2", "alpha", 200, 200),
        (3, "srv-alpha-3", "alpha", 200, 200),
        (4, "srv-alpha-4", "alpha", 200, 500),
        (5, "srv-alpha-5", "alpha", 500, 200),
        (6, "srv-alpha-6", "alpha", 500, 500),
        (7, "srv-beta-1", "beta", 200, 500),
        (8, "srv-beta-2", "beta", 200, 200),
    ]

    session = testing_session()
    session.add_all(
        [
            McpHandshakeReading(
                id=row_id,
                server_id=server_id,
                read_date=observed_at,
                init_status=init_status,
                tools_status=tools_status,
                protocol_version="2024-11-05",
                server_name=server_id,
                server_version="1.0.0",
                instructions="",
                capabilities="{}",
                www_auth=None,
                tool_count=1,
                tools_sha256="test-hash",
                source=source,
                observed_at=observed_at,
            )
            for row_id, server_id, source, init_status, tools_status in rows
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/handshake/status-mix")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 8, body
    assert body["init"]["ok"] == 6, body
    assert body["init"]["failed"] == 2, body
    assert body["tools"]["ok"] == 5, body
    assert body["tools"]["failed"] == 3, body
    assert body["both_failed"] == 1, body
    assert 0 <= body["init"]["failure_rate"] <= 1, body
    assert 0 <= body["tools"]["failure_rate"] <= 1, body
    assert len(body["by_source"]) == 2, body
    assert len(body["top_failing_servers"]) == 4, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)