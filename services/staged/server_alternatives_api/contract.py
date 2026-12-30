"""Acceptance self-test for the server alternatives API."""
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
    testing_session = sessionmaker(
        bind=engine, autoflush=False, autocommit=False
    )

    session = testing_session()
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv-detailed",
            read_date="2026-12-17",
            tool_name="search_jobs",
            description="Searches available jobs.",
            param_names=["query", "limit"],
            annotations={"evidence": "documented"},
            tool_sha256="detailed-search-hash",
            source="mcpsec_tools",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-detailed",
            read_date="2026-12-23",
            tool_name="search_jobs",
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="names-only-search-hash",
            source="a2ui_tools",
        )
    )
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-detailed",
            read_date="2026-12-23",
            init_status=200,
            tools_status=200,
            protocol_version=None,
            server_name=None,
            server_version=None,
            instructions=None,
            capabilities={},
            www_auth=None,
            tool_count=1,
            tools_sha256=None,
            source="a2ui_handshake",
        )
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

    client = TestClient(app)

    response = client.get("/api/alternatives/srv-detailed")
    assert response.status_code == 200, response.text
    response.json()

    unknown_response = client.get("/api/alternatives/srv-without-readings")
    assert unknown_response.status_code == 200, unknown_response.text

    def contains_unknown(value) -> bool:
        if isinstance(value, str):
            return value.upper() == "UNKNOWN" or "UNKNOWN" in value.upper()
        if isinstance(value, dict):
            return any(contains_unknown(item) for item in value.values())
        if isinstance(value, list):
            return any(contains_unknown(item) for item in value)
        return False

    assert contains_unknown(unknown_response.json()), unknown_response.text
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)