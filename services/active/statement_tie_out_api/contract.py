from __future__ import annotations

import json
import sys


def run() -> bool:
    from datetime import datetime, timezone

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

    s = TestingSession()
    s.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    s.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="HIGH"))
    s.add(
        McpToolListSnapshot(
            server_id="srv1",
            read_date="2026-12-17",
            tool_name="search",
            title="Search",
            description="Search indexed records",
            param_names=["query"],
            source="test",
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv1",
            read_date="2026-12-17",
            init_status="ok",
            tools_status="ok",
            protocol_version="2025-06-18",
            server_name="A",
            server_version="1.0.0",
            tool_count=1,
            source="test",
        )
    )
    s.add(
        McpRegistryEvent(
            registry_name="test-registry",
            version="1.0.0",
            server_id="srv1",
            published_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
            registry_type="npm",
            package="example-server",
            source="test",
        )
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

    response = c.get("/api/tie-out/srv1")
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body, dict), body
    assert body.get("server_id") == "srv1", body

    encoded = json.dumps(body, sort_keys=True, default=str)
    assert "2026-12-17" in encoded, body
    assert "search" in encoded.lower(), body
    assert "handshake" in encoded.lower(), body
    assert "registry" in encoded.lower(), body

    missing = c.get("/api/tie-out/srv2")
    assert missing.status_code == 200, missing.text
    missing_body = missing.json()
    assert isinstance(missing_body, dict), missing_body
    assert missing_body.get("server_id") == "srv2", missing_body
    missing_encoded = json.dumps(missing_body, sort_keys=True, default=str)
    assert "unknown" in missing_encoded.lower(), missing_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)