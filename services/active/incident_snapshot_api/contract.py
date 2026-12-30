"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import (
        Base,
        McpHandshakeReading,
        McpRegistryEvent,
        McpServerRegistry,
        McpToolListSnapshot,
    )

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        McpServerRegistry(
            server_id="srv1",
            name="Incident Test Server",
            risk_tier="HIGH",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            read_date="2026-12-23",
            tool_name="search",
            title="Search",
            description="Search the incident corpus",
            param_names="query",
            annotations="{}",
            tool_sha256="a" * 64,
            source="contract",
        )
    )
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv1",
            read_date="2026-12-23",
            init_status="ok",
            tools_status="ok",
            protocol_version="2025-03-26",
            server_name="Incident Test Server",
            server_version="1.0.0",
            tool_count=1,
            tools_sha256="a" * 64,
            source="contract",
        )
    )
    session.add(
        McpRegistryEvent(
            id=1,
            registry_name="npm",
            version="1.0.0",
            server_id="srv1",
            registry_type="npm",
            ecosystem="npm",
            package="incident-test-server",
            source="contract",
        )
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
    response = client.get(
        "/api/incident/srv1",
        params={"at": "2026-12-23T12:00:00Z"},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert isinstance(body, dict), body
    assert body["server_id"] == "srv1", body
    assert body.get("tools") or body.get("tool_snapshots") or body.get("snapshot"), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)