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

Run:  python -m services.staged.mcp_tool_snapshot_tool_count_distribution_api.contract
   ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    read_date = datetime(2024, 1, 1, tzinfo=timezone.utc)
    session = TestingSession()
    try:
        for server_id, count in (("contract-one", 1), ("contract-seven", 7), ("contract-sixty", 60)):
            for index in range(count):
                session.add(
                    McpToolListSnapshot(
                        server_id=server_id,
                        read_date=read_date,
                        tool_name=f"tool-{index}",
                    )
                )
        session.commit()
    finally:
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

    with TestClient(app) as client:
        response = client.get("/api/tool-snapshots/tool-count-distribution")
        assert response.status_code == 200, response.text
        body = response.json()

    bands = {item["band"]: item["servers"] for item in body["bands"]}
    assert bands.get("1-5") == 1, body
    assert bands.get("6-20") == 1, body
    assert bands.get("51-200") == 1, body
    assert body["total_servers"] == 3, body

    top_servers = body["top_servers"]
    assert len(top_servers) >= 3, body
    assert top_servers[0]["tool_count"] >= top_servers[1]["tool_count"], body
    assert top_servers[1]["tool_count"] >= top_servers[2]["tool_count"], body
    assert top_servers[0]["tool_count"] == 60, body
    assert top_servers[1]["tool_count"] == 7, body
    assert top_servers[2]["tool_count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)