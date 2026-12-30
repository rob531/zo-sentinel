"""Acceptance self-test for the protocol_adoption_api service."""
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
    from app.models import Base, McpHandshakeReading, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            server_id="srv-detailed",
            read_date="2026-12-17",
            init_status=200,
            tools_status=200,
            protocol_version="2025-06-18",
            server_name="Detailed Server",
            capabilities={"tools": True, "resources": False},
            tool_count=1,
            source="mcpx_detail",
        )
    )
    s.add(
        McpToolListSnapshot(
            server_id="srv-detailed",
            read_date="2026-12-17",
            tool_name="search",
            description="A detailed tool description.",
            param_names=["query", "limit"],
            annotations={"readOnly": True},
            source="mcpsec_detail",
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-names-only",
            read_date="2026-12-23",
            init_status=200,
            tools_status=200,
            protocol_version="2025-06-18",
            server_name="Names Only Server",
            capabilities={"tools": True},
            tool_count=1,
            source="a2ui_detail",
        )
    )
    s.add(
        McpToolListSnapshot(
            server_id="srv-names-only",
            read_date="2026-12-23",
            tool_name="lookup",
            source="a2ui_detail",
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-unknown",
            read_date="2026-12-28",
            init_status=401,
            tools_status=401,
            server_name="Unknown Server",
            tool_count=None,
            source="mcpx_unknown",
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
    response = client.get("/api/protocol-adoption")
    assert response.status_code == 200, response.text

    body = response.json()
    assert isinstance(body, dict), body
    assert "UNKNOWN" in json.dumps(body), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)