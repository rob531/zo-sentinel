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

Run:  python -m services.staged.mcp_unauth_access_mode_mix_api.contract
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
    from app.models import Base, McpUnauthAccess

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
        McpUnauthAccess(
            server_id="srv1",
            source="registry",
            unauth_access="none",
            url="https://example.test/srv1",
        )
    )
    s.add(
        McpUnauthAccess(
            server_id="srv2",
            source="registry",
            unauth_access="optional",
            url="https://example.test/srv2",
        )
    )
    s.add(
        McpUnauthAccess(
            server_id="srv3",
            source="registry",
            unauth_access="required",
            url="https://example.test/srv3",
        )
    )
    s.add(
        McpUnauthAccess(
            server_id="srv4",
            source="catalog",
            unauth_access="none",
            url="https://example.test/srv4",
        )
    )
    s.add(
        McpUnauthAccess(
            server_id="srv5",
            source="catalog",
            unauth_access="optional",
            url="https://example.test/srv5",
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
    r = c.get("/api/unauth-access/mode-mix")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_rows"] == 5, body
    assert body["distinct_servers"] == 5, body

    by_source = {entry["source"]: entry for entry in body["by_source"]}
    assert set(by_source) == {"registry", "catalog"}, body
    assert sum(mode["count"] for mode in by_source["registry"]["modes"]) == 3, body
    assert sum(mode["count"] for mode in by_source["catalog"]["modes"]) == 2, body
    assert {mode["mode"] for mode in by_source["registry"]["modes"]} == {
        "none",
        "optional",
        "required",
    }, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)