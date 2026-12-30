"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not a
silent skip.

Run:  python -m services.staged.handshake_capability_bundle_api.contract
"""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        Base.metadata.create_all(eng)
    except Exception:  # noqa: BLE001 -- fall back to the one table we need
        pass
    McpHandshakeReading.__table__.create(eng, checkfirst=True)

    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpHandshakeReading(
            server_id="srv-alpha",
            read_date="2024-01-01",
            init_status=1,
            tools_status=1,
            protocol_version="2024-11-05",
            server_name="Alpha",
            server_version="1.0.0",
            instructions="old",
            capabilities={"zeta": {"a": 1}, "alpha": {"b": 2}},
            www_auth=None,
            tool_count=3,
            tools_sha256="aaa",
            source="probe",
            observed_at=datetime(2024, 1, 1, 12, 0, 0),
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-alpha",
            read_date="2024-06-01",
            init_status=1,
            tools_status=1,
            protocol_version="2024-11-05",
            server_name="Alpha",
            server_version="1.2.0",
            instructions="new",
            capabilities={"tools": {}, "resources": {}, "prompts": {}},
            www_auth=None,
            tool_count=7,
            tools_sha256="bbb",
            source="probe",
            observed_at=datetime(2024, 6, 1, 12, 0, 0),
        )
    )
    s.add(
        McpHandshakeReading(
            server_id="srv-beta",
            read_date="2024-05-01",
            init_status=1,
            tools_status=0,
            protocol_version="2025-03-26",
            server_name="Beta",
            server_version="0.4.1",
            instructions="beta",
            capabilities={"tools": {}},
            www_auth="Bearer x",
            tool_count=1,
            tools_sha256="ccc",
            source="probe",
            observed_at=datetime(2024, 5, 1, 12, 0, 0),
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

    candidates = [
        r.path
        for r in app.routes
        if getattr(r, "path", "").endswith("/handshake/capability-bundles")
    ]
    assert candidates, "route /api/handshake/capability-bundles not mounted"
    api_paths = [p for p in candidates if "/api/" in p]
    path = (api_paths or candidates)[0]

    c = TestClient(app)
    r = c.get(path)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "bundles" in body, body
    bundles = body["bundles"]
    assert len(bundles) == 2, body

    alpha = [b for b in bundles if b["server_id"] == "srv-alpha"]
    beta = [b for b in bundles if b["server_id"] == "srv-beta"]
    assert len(alpha) == 1, body
    assert len(beta) == 1, body
    a = alpha[0]

    assert a["tool_count"] == 7, body
    assert a["server_version"] == "1.2.0", body
    assert a["capability_keys"] == sorted(a["capability_keys"]), body
    assert a["capability_keys"] == ["prompts", "resources", "tools"], body
    assert a["capability_count"] == len(a["capability_keys"]), body
    assert a["source"] == "probe", body
    assert a["observed_at"], body
    assert beta[0]["tool_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)