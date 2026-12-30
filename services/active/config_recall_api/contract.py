"""Acceptance self-test for the config recall API."""
from __future__ import annotations

import inspect
import sys
from datetime import datetime, timezone
from typing import Any


def _route_and_parameters(router: Any, server_id: str) -> tuple[str, dict[str, str]]:
    route = next(
        route
        for route in router.routes
        if "POST" in getattr(route, "methods", set())
        and getattr(route, "path", "").startswith("/api/recall")
    )
    signature = inspect.signature(route.endpoint)
    query_names = {
        name
        for name in signature.parameters
        if name != "session"
        and name not in getattr(route, "path_params", {})
    }
    query: dict[str, str] = {}
    for name in query_names:
        lowered = name.lower()
        if "server" in lowered:
            query[name] = server_id
        elif "read_date" in lowered:
            query[name] = "2026-12-23"
        elif lowered.startswith(("from", "start", "since")):
            query[name] = "2026-12-01"
        elif lowered.startswith(("to", "end", "until")):
            query[name] = "2026-12-31"
        elif "ecosystem" in lowered:
            query[name] = "npm"
        elif "package" in lowered:
            query[name] = "contract-package"
        elif "version" in lowered:
            query[name] = "1.0.0"
        else:
            query[name] = "contract"

    path = route.path
    for name in getattr(route, "path_params", {}):
        value = server_id if "server" in name.lower() else "contract"
        path = path.replace("{" + name + "}", value)
    return path, query


def _contains(value: Any, expected: str) -> bool:
    if isinstance(value, dict):
        return any(_contains(item, expected) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains(item, expected) for item in value)
    return isinstance(value, str) and expected in value.upper()


def _seed_handshake(session: Any) -> bool:
    from app.models import McpHandshakeReading

    columns = McpHandshakeReading.__mapper__.columns
    if "server_id" not in columns:
        return False

    integer_status_columns = []
    for name, column in columns.items():
        try:
            python_type = column.type.python_type
        except NotImplementedError:
            continue
        if python_type is int and ("status" in name.lower() or "code" in name.lower()):
            integer_status_columns.append(name)

    if not integer_status_columns:
        return False

    try:
        row = McpHandshakeReading(
            id=9001,
            server_id="contract-server",
            status_code=200,
        )
    except TypeError:
        row = McpHandshakeReading(id=9001, server_id="contract-server")

    for index, name in enumerate(integer_status_columns):
        setattr(row, name, 200 if "code" in name.lower() else index + 1)

    now = datetime.now(timezone.utc)
    for name, column in columns.items():
        if name in integer_status_columns or name in {"id", "server_id"}:
            continue
        if not column.nullable and column.default is None and column.server_default is None:
            try:
                python_type = column.type.python_type
            except NotImplementedError:
                continue
            if python_type is datetime:
                setattr(row, name, now)
            elif python_type is str:
                setattr(row, name, "contract")
            elif python_type is int:
                setattr(row, name, 0)
            elif python_type is bool:
                setattr(row, name, False)

    session.add(row)
    return True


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
        McpPackageProvenance,
        McpServerRegistry,
        McpToolListSnapshot,
        ServerIdentity,
    )

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(
        McpServerRegistry(
            server_id="contract-server",
            name="Contract Server",
            risk_tier="HIGH",
        )
    )
    session.add(
        ServerIdentity(  # session repair 2026-12-30: this model has no id column
            server_id="contract-server",
            base_key="contract-server",
            canonical_server_id="contract-server",
            identity_class="exact",
            identity_key="contract-server",
            rule="canonical",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=9101,
            server_id="contract-server",
            read_date="2026-12-17",
            tool_name="contract_shared_tool",
            title=None,
            description="Detailed contract tool",
            param_names=["query"],
            annotations={"hint": "contract"},
            tool_sha256="contract-shared-tool-sha256",
            source="mcpsec_contract",
            observed_at=datetime(2026, 12, 17, tzinfo=timezone.utc),
        )
    )
    session.add(
        McpToolListSnapshot(
            id=9102,
            server_id="contract-server",
            read_date="2026-12-23",
            tool_name="contract_shared_tool",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="contract-shared-tool-names-sha256",
            source="a2ui_contract",
            observed_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
        )
    )
    session.add(
        McpPackageProvenance(
            id=9201,
            server_id="contract-server",
            ecosystem="npm",
            package="contract-package",
            package_version="1.0.0",
            listing_url="https://example.invalid/contract-package",
            repo_url="https://example.invalid/contract-package.git",
            attestation="contract-attestation",
            trail={"source": "contract"},
            source="contract",
            checked_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
        )
    )
    _seed_handshake(session)
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session
    client = TestClient(app)

    known_path, known_query = _route_and_parameters(router, "contract-server")
    response = client.post(known_path, params=known_query)
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(response.content) < 1_000_000
    if _contains(body, "ADDED") or _contains(body, "REMOVED"):
        assert _contains(body, "CHANGED"), body

    unknown_path, unknown_query = _route_and_parameters(router, "contract-unknown-server")
    unknown_response = client.post(unknown_path, params=unknown_query)
    assert unknown_response.status_code == 200, unknown_response.text
    unknown_body = unknown_response.json()
    assert _contains(unknown_body, "UNKNOWN"), unknown_body
    assert len(unknown_response.content) < 1_000_000

    date_query = {
        name: value
        for name, value in known_query.items()
        if "date" in name.lower()
    }
    if date_query:
        malformed_query = dict(known_query)
        malformed_query.update({name: "not-a-date" for name in date_query})
        malformed_response = client.post(known_path, params=malformed_query)
        assert malformed_response.status_code == 400, malformed_response.text

    assert McpHandshakeReading.__tablename__ == "mcp_handshake_readings"
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)