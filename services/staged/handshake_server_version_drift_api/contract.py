"""Acceptance self-test for the handshake server-version drift API."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import date, datetime
    from typing import Any

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading, McpServerRegistry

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
            McpServerRegistry(server_id="drift-server", name="Drift Server"),
            McpServerRegistry(server_id="stable-server", name="Stable Server"),
            McpServerRegistry(server_id="unversioned-server", name="Unversioned Server"),
            McpHandshakeReading(
                id=1,
                server_id="drift-server",
                read_date=date(2025, 1, 1),
                server_name="Drift Server",
                server_version="1.0.0",
                protocol_version="2024-11-05",
                tool_count=3,
                observed_at=datetime(2025, 1, 1, 12, 0, 0),
            ),
            McpHandshakeReading(
                id=2,
                server_id="drift-server",
                read_date=date(2025, 1, 10),
                server_name="Drift Server",
                server_version="2.0.0",
                protocol_version="2024-11-05",
                tool_count=4,
                observed_at=datetime(2025, 1, 10, 12, 0, 0),
            ),
            McpHandshakeReading(
                id=3,
                server_id="stable-server",
                read_date=date(2025, 1, 2),
                server_name="Stable Server",
                server_version="1.0.0",
                protocol_version="2024-11-05",
                tool_count=2,
                observed_at=datetime(2025, 1, 2, 12, 0, 0),
            ),
            McpHandshakeReading(
                id=4,
                server_id="unversioned-server",
                read_date=date(2025, 1, 3),
                server_name="Unversioned Server",
                server_version=None,
                protocol_version="2024-11-05",
                tool_count=1,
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

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    def find_drift_record(value: Any) -> dict[str, Any] | None:
        if isinstance(value, dict):
            if value.get("server_id") == "drift-server":
                return value
            for child in value.values():
                found = find_drift_record(child)
                if found is not None:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = find_drift_record(child)
                if found is not None:
                    return found
        return None

    with TestClient(test_app) as client:
        response = client.get("/api/handshake/server-version-drift")
        assert response.status_code == 200, response.text

        body = response.json()
        summary = body["summary"]
        assert summary["servers_with_drift"] == 1, body
        assert summary["unversioned_servers"] == 1, body

        drift = find_drift_record(body)
        assert drift is not None, body
        assert drift["distinct_versions"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)