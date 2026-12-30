"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity). A
non-zero exit keeps the service in staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1), not
a silent skip. That is the deliberate inverse of the 74% Tier-0 degradation
(FU-031) that let presence pass for correctness.

Run:  python -m services.staged.tool_param_name_top_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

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
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            read_date=datetime(2024, 1, 1),
            tool_name="tool_one",
            param_names=["cursor"],
        )
    )
    s.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv2",
            read_date=datetime(2024, 1, 2),
            tool_name="tool_two",
            param_names=["cursor"],
        )
    )
    s.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv1",
            read_date=datetime(2024, 1, 3),
            tool_name="tool_three",
            param_names=["cursor"],
        )
    )
    s.add(
        McpToolListSnapshot(
            id=4,
            server_id="srv3",
            read_date=datetime(2024, 1, 4),
            tool_name="tool_four",
            param_names=["limit"],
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
    r = c.get("/api/tools/param-names?limit=25")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["distinct_params"] == 2, body
    assert body["total_params"] == 4, body
    top = {entry["param_name"]: entry for entry in body["top"]}
    assert top["cursor"]["count"] == 3, body
    assert top["cursor"]["server_count"] == 2, body
    assert top["limit"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)