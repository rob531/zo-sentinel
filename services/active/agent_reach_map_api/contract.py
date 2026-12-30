"""Acceptance self-test for the agent reach map service."""
from __future__ import annotations

import hashlib
import sys
from typing import Any


def _contains_unknown(value: Any) -> bool:
    if isinstance(value, str):
        return value.upper() == "UNKNOWN"
    if isinstance(value, dict):
        return any(_contains_unknown(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains_unknown(item) for item in value)
    return False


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
            server_id="srv-detailed",
            read_date="2026-12-22",
            tool_name="read_file",
            title=None,
            description="Reads a file from the workspace.",
            param_names=["path"],
            annotations={"readOnlyHint": True},
            tool_sha256=hashlib.sha256(b"read_file").hexdigest(),
            source="mcpsec_test",
        )
    )
    session.add(
        McpToolListSnapshot(
            server_id="srv-names-only",
            read_date="2026-12-23",
            tool_name="send_email",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256=hashlib.sha256(b"send_email").hexdigest(),
            source="a2ui_test",
        )
    )
    session.add(
        McpHandshakeReading(
            server_id="srv-detailed",
            read_date="2026-12-22",
            init_status=200,
            tools_status=200,
            protocol_version=None,
            server_name="Detailed server",
            server_version=None,
            instructions=None,
            capabilities={},
            www_auth=None,
            tool_count=1,
            tools_sha256=hashlib.sha256(b"read_file").hexdigest(),
            source="mcpsec_test",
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

    server_ids = ["srv-detailed", "srv-names-only", "srv-unknown"]
    payloads = [
        {"server_ids": server_ids},
        {"servers": server_ids},
        server_ids,
    ]
    query_variants = [
        {},
        {"read_date": "2026-12-23"},
        {"date": "2026-12-23"},
    ]

    response = None
    for payload in payloads:
        for params in query_variants:
            candidate = client.post("/api/reach", json=payload, params=params)
            if candidate.status_code == 200 and _contains_unknown(candidate.json()):
                response = candidate
                break
        if response is not None:
            break

    assert response is not None, "reach map did not return an UNKNOWN server"
    assert response.status_code == 200, response.text
    assert _contains_unknown(response.json()), response.json()
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)