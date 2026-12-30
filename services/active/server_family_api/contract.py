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
        McpRegistryEvent,  # session repair 2026-12-30: the logic reads this table
        McpToolListSnapshot,
        ServerIdentity,
    )

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(
        engine,
        tables=[
            McpToolListSnapshot.__table__,
            McpHandshakeReading.__table__,
            McpRegistryEvent.__table__,
            ServerIdentity.__table__,
        ],
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(
        ServerIdentity(
            server_id="srv1",
            canonical_server_id="srv1",
            identity_class="canonical",
            identity_key="srv1",
            base_key="srv1",
            rule="exact",
        )
    )
    session.add(
        ServerIdentity(
            server_id="srv2",
            canonical_server_id="srv1",
            identity_class="alias",
            identity_key="srv2",
            base_key="srv2",
            rule="manual",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=101,
            server_id="srv1",
            read_date="2026-12-17",
            tool_name="search",
            title=None,
            description="Search the indexed corpus",
            param_names=["query"],
            annotations={"readOnly": True},
            tool_sha256="detailed-tool-sha",
            source="mcpsec_test",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=102,
            server_id="srv1",
            read_date="2026-12-23",
            tool_name="search",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="name-only-tool-sha",
            source="a2ui_test",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=103,
            server_id="srv2",
            read_date="2026-12-23",
            tool_name="search",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="name-only-tool-sha",
            source="a2ui_test",
        )
    )
    session.add(
        McpHandshakeReading(
            id=201,
            server_id="srv1",
            read_date="2026-12-23",
            init_status=200,
            tools_status=200,
            protocol_version="2025-03-26",
            server_name="Example Server",
            server_version="1.0.0",
            instructions="Use search to find relevant material.",
            capabilities={"tools": {}},
            www_auth=None,
            tool_count=1,
            tools_sha256="tools-sha",
            source="a2ui_test",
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

    response = client.get("/api/families/srv1")
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), dict), response.text

    unknown_response = client.get("/api/families/unknown-server")
    assert unknown_response.status_code == 200, unknown_response.text
    unknown_body = unknown_response.json()

    def contains_unknown(value):
        if value == "UNKNOWN":
            return True
        if isinstance(value, dict):
            return any(contains_unknown(item) for item in value.values())
        if isinstance(value, list):
            return any(contains_unknown(item) for item in value)
        return False

    assert contains_unknown(unknown_body), unknown_body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)