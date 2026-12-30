"""Acceptance self-test for the shared-dependency API."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone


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

    observed_at = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    s = TestingSession()
    s.add(
        McpServerRegistry(
            server_id="srv-alpha",
            name="Alpha MCP",
            url="https://api.shared.test/mcp",
            risk_tier="HIGH",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv-beta",
            name="Beta MCP",
            url="https://api.shared.test/mcp",
            risk_tier="MEDIUM",
        )
    )
    s.add(
        McpToolListSnapshot(
            server_id="srv-alpha",
            read_date="2026-12-23",
            tool_name="weather.lookup",
            title="Weather lookup",
            description="Look up weather conditions for a location.",
            param_names='["location"]',
            source="anonymous",
            observed_at=observed_at,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-alpha",
            read_date="2026-12-23",
            init_status="ok",
            tools_status="ok",
            protocol_version="2025-06-18",
            server_name="Alpha MCP",
            server_version="1.0.0",
            capabilities='{"tools":true}',
            tool_count=1,
            source="anonymous",
            observed_at=observed_at,
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-beta",
            read_date="2026-12-23",
            init_status="ok",
            tools_status="unknown",
            protocol_version="2025-06-18",
            server_name="Beta MCP",
            server_version="1.0.0",
            capabilities=None,
            tool_count=None,
            source="anonymous",
            observed_at=observed_at,
        )
    )
    s.add(
        McpRegistryEvent(
            registry_name="shared-alpha",
            version="1.0.0",
            server_id="srv-alpha",
            published_at=observed_at,
            remote_host="api.shared.test",
            remote_path="/mcp",
            registry_type="http",
            ecosystem="python",
            package="alpha-mcp",
            source="registry",
            observed_at=observed_at,
        )
    )
    s.add(
        McpRegistryEvent(
            registry_name="shared-beta",
            version="2.0.0",
            server_id="srv-beta",
            published_at=observed_at,
            remote_host="api.shared.test",
            remote_path="/mcp",
            registry_type="http",
            ecosystem="python",
            package="beta-mcp",
            source="registry",
            observed_at=observed_at,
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

    client = TestClient(app)
    response = client.post(
        "/api/shared-ground",
        json={
            "servers": ["srv-alpha", "srv-beta"],
            "shared_hosts": ["api.shared.test"],
            "sign_in_providers": ["https://idp.shared.test"],
            "addresses": ["203.0.113.10"],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body, dict), body

    encoded = json.dumps(body, sort_keys=True)
    for expected in (
        "srv-alpha",
        "srv-beta",
        "api.shared.test",
        "idp.shared.test",
        "203.0.113.10",
    ):
        assert expected in encoded, (expected, body)
    assert "unknown" in encoded.lower(), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)