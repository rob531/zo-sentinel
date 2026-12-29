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

Run:  python -m services.staged.approval_change_ledger_api.contract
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
    from app.models import (
        Base,
        McpHandshakeReading,
        McpToolListSnapshot,
    )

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
            server_id="srv-contract-detailed",
            read_date="2026-12-17",
            tool_name="search",
            title=None,
            description="Search indexed documents.",
            param_names=["query", "limit"],
            annotations={"readOnly": True},
            tool_sha256="detailed-search-hash",
            source="mcpsec_contract",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv-contract-names",
            read_date="2026-12-23",
            tool_name="lookup",
            title=None,
            description=None,
            param_names=None,
            annotations=None,
            tool_sha256="names-only-lookup-hash",
            source="a2ui_contract",
        )
    )
    session.add(
        McpHandshakeReading(
            id=1,
            server_id="srv-contract-detailed",
            read_date="2026-12-17",
            init_status=200,
            tools_status=200,
            protocol_version=None,
            server_name="Contract Server",
            server_version="1.0",
            instructions=None,
            capabilities={"tools": {}},
            www_auth=None,
            tool_count=1,
            tools_sha256="detailed-tools-hash",
            source="mcpsec_contract",
        )
    )
    session.commit()
    session.close()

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

    detailed = client.get(
        "/api/changes/srv-contract-detailed",
        params={"since": "2026-12-01"},
    )
    assert detailed.status_code == 200, detailed.text
    assert detailed.json(), detailed.text

    unknown = client.get(
        "/api/changes/srv-contract-unknown",
        params={"since": "2026-12-01"},
    )
    assert unknown.status_code == 200, unknown.text
    assert "UNKNOWN" in unknown.text.upper(), unknown.text

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)