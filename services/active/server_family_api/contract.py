"""Acceptance self-test for the server_family_api service."""

from __future__ import annotations

import json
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
        ServerIdentity,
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
    session.add(McpServerRegistry(server_id="srv1", name="Primary server"))
    session.add(McpServerRegistry(server_id="srv2", name="Sibling server"))
    session.add(McpServerRegistry(server_id="srv3", name="Unrelated server"))

    session.add(
        ServerIdentity(
            server_id="srv1",
            canonical_server_id="srv1",
            identity_key="srv1",
            base_key="family-tools",
            identity_class="canonical",
            rule="acceptance-test",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv2",
            canonical_server_id="srv1",
            identity_key="srv2",
            base_key="family-tools",
            identity_class="alias",
            rule="acceptance-test",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv3",
            canonical_server_id="srv3",
            identity_key="srv3",
            base_key="unrelated",
            identity_class="canonical",
            rule="acceptance-test",
        )
    )

    read_date = "2026-12-28"
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            read_date=read_date,
            tool_name="search",
            title="Search",
            description="Search title for the primary server",
            param_names='["query"]',
            annotations='{"readOnly": true}',
            tool_sha256="tool-hash-search",
            source="acceptance-test",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv2",
            read_date=read_date,
            tool_name="search",
            title="Search sibling",
            description="Search title for the sibling server",
            param_names='["query", "limit"]',
            annotations='{"readOnly": false}',
            tool_sha256="tool-hash-search",
            source="acceptance-test",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv3",
            read_date=read_date,
            tool_name="fetch",
            title="Fetch",
            description="A different tool",
            param_names='["url"]',
            annotations="{}",
            tool_sha256="tool-hash-fetch",
            source="acceptance-test",
        )
    )

    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv1",
            read_date=read_date,
            init_status="ok",
            tools_status="ok",
            protocol_version="2025-03-26",
            server_name="Primary server",
            server_version="1.0.0",
            instructions="Primary",
            capabilities='{"tools": {}}',
            www_auth=None,
            tool_count=1,
            tools_sha256="tool-hash-search",
            source="acceptance-test",
        )
    )
    session.add(
        McpHandshakeReading(
            id=2,
            server_id="srv2",
            read_date=read_date,
            init_status="ok",
            tools_status="ok",
            protocol_version="2025-03-26",
            server_name="Sibling server",
            server_version="1.0.0",
            instructions="Sibling",
            capabilities='{"tools": {}}',
            www_auth=None,
            tool_count=1,
            tools_sha256="tool-hash-search",
            source="acceptance-test",
        )
    )
    session.add(
        McpHandshakeReading(
            id=3,
            server_id="srv3",
            read_date=read_date,
            init_status="ok",
            tools_status="ok",
            protocol_version="2025-03-26",
            server_name="Unrelated server",
            server_version="1.0.0",
            instructions="Unrelated",
            capabilities='{"tools": {}}',
            www_auth=None,
            tool_count=1,
            tools_sha256="tool-hash-fetch",
            source="acceptance-test",
        )
    )

    session.add(
        McpRegistryEvent(
            id=1,
            registry_name="acceptance-primary",
            version="1.0.0",
            server_id="srv1",
            remote_host="primary.example",
            remote_path="/primary",
            registry_type="npm",
            ecosystem="npm",
            package="primary-package",
            source="acceptance-test",
        )
    )
    session.add(
        McpRegistryEvent(
            id=2,
            registry_name="acceptance-sibling",
            version="1.0.0",
            server_id="srv2",
            remote_host="sibling.example",
            remote_path="/sibling",
            registry_type="npm",
            ecosystem="npm",
            package="sibling-package",
            source="acceptance-test",
        )
    )
    session.commit()
    session.close()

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
    response = client.get("/api/families/srv1")
    assert response.status_code == 200, response.text

    body = response.json()
    assert isinstance(body, dict), body
    payload = json.dumps(body, sort_keys=True)

    assert "srv1" in payload, body
    assert "srv2" in payload, body
    assert "srv3" not in payload, body
    assert "Search sibling" in payload, body
    assert "primary.example" in payload, body
    assert "sibling.example" in payload, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)