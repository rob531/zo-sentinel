"""Acceptance self-test for the staged tool-name collision API."""
from __future__ import annotations

import hashlib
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
    from app.models import Base, McpHandshakeReading, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    observed_at = datetime.now(timezone.utc)
    tool_name = "shared_tool"
    names_only_hash = hashlib.sha256(tool_name.encode("utf-8")).hexdigest()

    session = TestingSession()
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv-detailed",
            read_date="2026-12-17",
            tool_name=tool_name,
            title=None,
            description="A tool with a recorded description.",
            param_names=["query"],
            annotations={"hint": "detailed"},
            tool_sha256=hashlib.sha256(
                b"detailed-shared-tool"
            ).hexdigest(),
            source="mcpsec_contract",
            observed_at=observed_at,
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-names-only",
            read_date="2026-12-23",
            tool_name=tool_name,
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256=names_only_hash,
            source="a2ui_contract",
            observed_at=observed_at,
        )
    )
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-detailed",
            read_date="2026-12-17",
            init_status=200,
            tools_status=200,
            protocol_version=None,
            server_name=None,
            server_version=None,
            instructions=None,
            capabilities=None,
            www_auth=None,
            tool_count=1,
            tools_sha256=names_only_hash,
            source="mcpx_contract",
            observed_at=observed_at,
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

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_get_session

    client = TestClient(application)
    endpoint = "/api/collisions"

    # The service accepts a posted set of servers.  Try the accepted request
    # shape without importing or calling any logic function.
    request_variants = [
        ("server_ids", {"server_ids": ["srv-detailed", "srv-names-only"]}),
        ("servers", {"servers": ["srv-detailed", "srv-names-only"]}),
        ("server_set", {"server_set": ["srv-detailed", "srv-names-only"]}),
        ("list", ["srv-detailed", "srv-names-only"]),
    ]

    selected_shape = None
    selected_response = None
    for shape, payload in request_variants:
        response = client.post(endpoint, json=payload)
        if response.status_code == 200:
            selected_shape = shape
            selected_response = response
            break

    assert selected_response is not None, "POST /api/collisions did not return 200"
    body = selected_response.json()
    encoded_body = json.dumps(body, default=str)
    assert "srv-detailed" in encoded_body, body
    assert "srv-names-only" in encoded_body, body

    def contains_unknown(value) -> bool:
        if isinstance(value, dict):
            return any(
                contains_unknown(key) or contains_unknown(item)
                for key, item in value.items()
            )
        if isinstance(value, list):
            return any(contains_unknown(item) for item in value)
        if isinstance(value, str):
            return "unknown" in value.lower()
        return False

    if selected_shape == "list":
        unknown_payload = ["srv-detailed", "srv-unknown"]
    else:
        unknown_payload = dict(selected_response.request.__class__.__name__ and request_variants[0][1])
        unknown_payload[selected_shape] = ["srv-detailed", "srv-unknown"]

    unknown_response = client.post(endpoint, json=unknown_payload)
    assert unknown_response.status_code == 200, unknown_response.text
    unknown_body = unknown_response.json()
    assert "srv-unknown" in json.dumps(unknown_body, default=str), unknown_body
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