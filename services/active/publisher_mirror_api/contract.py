"""Acceptance self-test for the publisher_mirror_api service."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading, McpToolListSnapshot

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
        McpToolListSnapshot(
            id=1,
            server_id="mirror-server",
            read_date="2026-12-17",
            tool_name="alpha",
            title=None,
            description="A tool whose details were recorded.",
            param_names=["query"],
            annotations={"reads": True},
            tool_sha256="detailed-alpha-hash",
            source="mcpsec_detailed",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="mirror-server",
            read_date="2026-12-28",
            tool_name="beta",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="names-only-beta-hash",
            source="a2ui_names_only",
        )
    )
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="mirror-server",
            read_date="2026-12-28",
            init_status=200,
            tools_status=200,
            protocol_version="2025-06-18",
            server_name="Mirror server",
            server_version="1.0.0",
            instructions=None,
            capabilities={"tools": {}},
            www_auth=None,
            tool_count=2,
            tools_sha256="tools-hash",
            source="a2ui_handshake",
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

    with TestClient(app) as client:
        response = client.get("/api/mirror/mirror-server")
        assert response.status_code == 200, response.text
        body = response.json()
        assert isinstance(body, dict), body
        rendered = response.text
        assert "alpha" in rendered, body
        assert "beta" in rendered, body

        unknown = client.get("/api/mirror/does-not-exist")
        assert unknown.status_code == 200, unknown.text
        unknown_body = unknown.json()
        assert isinstance(unknown_body, dict), unknown_body

        def contains_unknown(value):
            if isinstance(value, dict):
                return any(
                    contains_unknown(item) for item in value.values()
                )
            if isinstance(value, list):
                return any(contains_unknown(item) for item in value)
            return value == "UNKNOWN"

        assert contains_unknown(unknown_body), unknown_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)