"""Contract acceptance self-test for the handshake capability mix API."""
from __future__ import annotations

import sys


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
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-1",
            read_date="2025-01-01",
            protocol_version="2024-11-05",
            source="REGISTRY_NAME",
            capabilities={"tools": {}, "resources": {}},
        )
    )
    session.add(
        McpHandshakeReading(
            id=2,
            server_id="srv-2",
            read_date="2025-01-01",
            protocol_version="2024-11-05",
            source="REGISTRY_NAME",
            capabilities={"tools": {}, "prompts": {}},
        )
    )
    session.add(
        McpHandshakeReading(
            id=3,
            server_id="srv-3",
            read_date="2025-01-01",
            protocol_version="2024-11-05",
            source="REGISTRY_NAME",
            capabilities=None,
        )
    )
    session.commit()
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
    response = client.get(
        "/api/handshake/capability-mix",
        params={"source": "REGISTRY_NAME"},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_handshakes"] == 3, body

    by_source = body["by_source"]
    assert isinstance(by_source, list), body
    assert by_source, body

    tool_count = sum(
        int(entry["capability_counts"].get("tools", 0))
        for entry in by_source
    )
    assert tool_count == 2, body
    assert sum(
        int(entry["capability_counts"].get("resources", 0))
        for entry in by_source
    ) == 1, body
    assert sum(
        int(entry["capability_counts"].get("prompts", 0))
        for entry in by_source
    ) == 1, body
    assert all(
        "null" not in entry["capability_counts"]
        for entry in by_source
    ), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)