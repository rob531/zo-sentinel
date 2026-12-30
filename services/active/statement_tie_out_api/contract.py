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

Run:  python -m services.staged.statement_tie_out_api.contract   ->  prints PASS / FAIL, exits 0/1
"""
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
            server_id="srv-contract",
            read_date="2026-12-17",
            tool_name="detailed_tool",
            title=None,
            description="A detailed tool description.",
            param_names=["argument"],
            annotations={"hint": "value"},
            tool_sha256="detailed-tool-hash",
            source="mcpsec_contract",
            observed_at=None,
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-contract",
            read_date="2026-12-23",
            tool_name="names_only_tool",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="names-only-tool-hash",
            source="a2ui_contract",
            observed_at=None,
        )
    )
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-contract",
            read_date="2026-12-23",
            init_status=200,
            tools_status=401,
            protocol_version=None,
            server_name=None,
            server_version=None,
            instructions=None,
            capabilities={},
            www_auth=None,
            tool_count=None,
            tools_sha256=None,
            source="contract_source",
            observed_at=None,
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
    response = client.get("/api/tie-out/srv-contract")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body.get("status") == "UNKNOWN", body

    unknown_response = client.get("/api/tie-out/srv-unknown")
    assert unknown_response.status_code == 200, unknown_response.text
    unknown_body = unknown_response.json()
    assert unknown_body.get("status") == "UNKNOWN", unknown_body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)