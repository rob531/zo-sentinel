"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.model_eye_view_api.contract   ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys


def _contains_unknown(value: object) -> bool:
    if isinstance(value, str):
        return value == "UNKNOWN"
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
    from app.models import McpHandshakeReading, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(eng)
    McpToolListSnapshot.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-model-view",
            read_date="2026-12-23",
            init_status=200,
            tools_status=401,
            protocol_version="2025-06-18",
            server_name="Example MCP",
            server_version="1.0",
            instructions="Use the available tools.",
            capabilities={"tools": {}},
            tool_count=1,
            source="mcpx_test",
        )
    )
    s.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv-model-view",
            read_date="2026-12-17",
            tool_name="alpha",
            description="A detailed tool description.",
            param_names=["query"],
            annotations={"readOnlyHint": True},
            source="mcpsec_test",
        )
    )
    s.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-model-view",
            read_date="2026-12-23",
            tool_name="alpha",
            description=None,
            title=None,
            param_names=None,
            annotations=None,
            source="a2ui_test",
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

    c = TestClient(app)

    r = c.get("/api/model-view/srv-model-view")
    assert r.status_code == 200, r.text
    body = r.json()
    assert isinstance(body, dict), body
    assert not _contains_unknown(body), body

    unknown = c.get("/api/model-view/unknown-server")
    assert unknown.status_code == 200, unknown.text
    unknown_body = unknown.json()
    assert isinstance(unknown_body, dict), unknown_body
    assert _contains_unknown(unknown_body), unknown_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)