"""Acceptance self-test for the handshake server-name vendor API."""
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
    from app.models import Base, McpHandshakeReading

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpHandshakeReading(
                read_date=datetime(2025, 1, 1),
                server_id="acme-1",
                server_name="Acme Alpha One",
                server_version="1.0.0",
                protocol_version="2024-11-05",
                tool_count=2,
                observed_at=datetime(2025, 1, 1, 12, 0, 0),
            ),
            McpHandshakeReading(
                read_date=datetime(2025, 1, 1),
                server_id="acme-2",
                server_name="Acme Alpha Two",
                server_version="2.0.0",
                protocol_version="2024-11-05",
                tool_count=4,
                observed_at=datetime(2025, 1, 2, 12, 0, 0),
            ),
            McpHandshakeReading(
                read_date=datetime(2025, 1, 1),
                server_id="globex-1",
                server_name="Globex Beta One",
                server_version="3.0.0",
                protocol_version="2024-11-05",
                tool_count=8,
                observed_at=datetime(2025, 1, 3, 12, 0, 0),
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

    with TestClient(app) as client:
        response = client.get("/api/handshake/server-name-vendor")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["total_servers"] == 3, body
        assert len(body["vendors"]) == 2, body

        vendors = {item["vendor"]: item for item in body["vendors"]}
        assert set(vendors) == {"acme alpha", "globex beta"}, body

        acme = vendors["acme alpha"]
        assert acme["server_count"] == 2, body
        assert acme["distinct_server_versions"] == 2, body
        assert acme["avg_tool_count"] == 3.0, body

        globex = vendors["globex beta"]
        assert globex["server_count"] == 1, body
        assert globex["distinct_server_versions"] == 1, body
        assert globex["avg_tool_count"] == 8.0, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)