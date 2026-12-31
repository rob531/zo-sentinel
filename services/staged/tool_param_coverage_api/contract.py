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

Run:  python -m services.staged.tool_param_coverage_api.contract
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone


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

    now = datetime.now(timezone.utc)
    s = TestingSession()
    s.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv1",
                tool_name="tool_a",
                param_names=["shared", "only_a"],
                observed_at=now,
                read_date=date.today(),
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv1",
                tool_name="tool_b",
                param_names=["shared", "only_b"],
                observed_at=now,
                read_date=date.today(),
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv2",
                tool_name="tool_c",
                param_names=["shared", "only_c"],
                observed_at=now,
                read_date=date.today(),
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv3",
                tool_name="tool_d",
                param_names=["only_d"],
                observed_at=now,
                read_date=date.today(),
            ),
        ]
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

    client = TestClient(app)
    response = client.get("/api/tools/params/coverage?days=90")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 90, body
    assert isinstance(body["param_count"], int), body
    assert isinstance(body["top_params"], list), body

    shared = next(item for item in body["top_params"] if item["param"] == "shared")
    assert shared["server_count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)