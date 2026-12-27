"""Acceptance self-test for the handshake init-status failure API."""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        for server_id, init_status in (
            ("srv-ok", 0),
            ("srv-failed", 500),
            ("srv-never", None),
        ):
            for read_date in (date(2025, 1, 1), date(2025, 1, 2)):
                session.add(
                    McpHandshakeReading(
                        server_id=server_id,
                        read_date=read_date,
                        init_status=init_status,
                        protocol_version="2024-11-05",
                        tool_count=3,
                        tools_status="ok",
                        observed_at=datetime.now(timezone.utc),
                    )
                )
        session.commit()
    finally:
        session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/handshake/init-status-failures")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_readings"] == 6, body
    assert len(body["by_init_status"]) == 3, body

    by_status = {item["status"]: item for item in body["by_init_status"]}
    assert by_status["ok"]["count"] == 2, body
    assert by_status["failed"]["count"] == 2, body
    assert by_status["never_read"]["count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)