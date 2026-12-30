"""Acceptance self-test for the staged registry name ledger API."""
from __future__ import annotations

import hashlib
import sys
from datetime import datetime, timezone
from typing import Any


def _contains_status(payload: Any, status: str) -> bool:
    if isinstance(payload, dict):
        return any(
            _contains_status(value, status)
            for value in payload.values()
        )
    if isinstance(payload, list):
        return any(_contains_status(value, status) for value in payload)
    return payload == status


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import (
        McpHandshakeReading,
        McpRegistryEvent,
        McpToolListSnapshot,
        ServerIdentity,
    )

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    for model in (
        McpRegistryEvent,
        McpToolListSnapshot,
        McpHandshakeReading,
        ServerIdentity,
    ):
        model.__table__.create(engine, checkfirst=True)

    TestingSession = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    observed_at = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
    session = TestingSession()
    session.add(
        McpRegistryEvent(
            id=1,
            registry_name="contract-widget",
            version="1.0.0",
            server_id="srv-contract",
            published_at=datetime(2026, 12, 21, 9, 30, tzinfo=timezone.utc),
            remote_host="registry.contract.test",
            remote_path="/packages/contract-widget",
            registry_type="npm",
            ecosystem="npm",
            package="contract-widget",
            source="contract_registry",
            observed_at=observed_at,
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-contract",
            read_date="2026-12-22",
            tool_name="detailed-tool",
            title=None,
            description="A tool recorded by the detailed MCPsec reader.",
            param_names=["query"],
            annotations={"readOnlyHint": True},
            tool_sha256="a" * 64,
            source="mcpsec_contract",
            observed_at=observed_at,
        )
    )
    session.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv-contract",
            read_date="2026-12-23",
            tool_name="names-only-tool",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256=hashlib.sha256(b"names-only-tool").hexdigest(),
            source="a2ui_contract",
            observed_at=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
        )
    )

    handshake = McpHandshakeReading(
        id=4,
        server_id="srv-contract",
        observed_at=observed_at,
    )
    status_columns = [
        column
        for column in McpHandshakeReading.__table__.columns
        if "status" in column.name.lower()
        and column.type.__class__.__name__ == "Integer"
    ]
    assert status_columns, "McpHandshakeReading exposes no INTEGER status column"
    for column in status_columns:
        setattr(handshake, column.name, 200)
    session.add(handshake)

    session.add(
        ServerIdentity(
            server_id="srv-contract",
            base_key="contract-widget",
            canonical_server_id="srv-contract",
            identity_class="canonical",
            identity_key="srv-contract",
            rule="contract acceptance seed",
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

    operation = next(
        operation
        for path, item in app.openapi()["paths"].items()
        if path.startswith("/api/names/")
        for operation in item.values()
        if isinstance(operation, dict) and "parameters" in operation
    )
    parameters = operation["parameters"]
    server_parameter = next(
        (
            parameter["name"]
            for parameter in parameters
            if "server_id" in parameter["name"].lower()
        ),
        None,
    )
    date_parameter = next(
        (
            parameter["name"]
            for parameter in parameters
            if "date" in parameter["name"].lower()
        ),
        None,
    )
    assert date_parameter, "the route must expose a date query parameter"

    known_params = {date_parameter: "2026-12-23"}
    if server_parameter:
        known_params[server_parameter] = "srv-contract"

    response = client.get(
        "/api/names/contract-widget",
        params=known_params,
    )
    assert response.status_code == 200, response.text
    known_body = response.json()
    assert _contains_status(known_body, "CHANGED"), known_body

    unknown_params = dict(known_params)
    if server_parameter:
        unknown_params[server_parameter] = "srv-unknown"
    else:
        unknown_params = {date_parameter: "2026-12-23"}
    response = client.get(
        "/api/names/contract-widget",
        params=unknown_params,
    )
    assert response.status_code == 200, response.text
    assert _contains_status(response.json(), "UNKNOWN"), response.json()

    response = client.get(
        "/api/names/contract-widget",
        params={**known_params, date_parameter: "not-a-date"},
    )
    assert response.status_code == 400, response.text
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)