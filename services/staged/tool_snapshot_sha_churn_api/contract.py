"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.<stage>.<name>.contract` -- and a zero exit is the proof
that the service boots, mounts, serves 200, and returns a schema-valid body over
the REAL data layer (overridden to an in-memory SQLite for hermeticity).

Run:  python -m services.staged.tool_snapshot_sha_churn_api.contract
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

    first = datetime(2025, 1, 1, 12, 0, 0)
    second = datetime(2025, 1, 2, 12, 0, 0)
    third = datetime(2025, 1, 3, 12, 0, 0)

    s = TestingSession()
    s.add_all(
        [
            McpToolListSnapshot(
                server_id="srv-1",
                tool_name="tool_a",
                tool_sha256="sha-1",
                read_date=first,
                observed_at=first,
                source="test",
            ),
            McpToolListSnapshot(
                server_id="srv-2",
                tool_name="tool_a",
                tool_sha256="sha-2a",
                read_date=first,
                observed_at=first,
                source="test",
            ),
            McpToolListSnapshot(
                server_id="srv-2",
                tool_name="tool_a",
                tool_sha256="sha-2b",
                read_date=second,
                observed_at=second,
                source="test",
            ),
            McpToolListSnapshot(
                server_id="srv-3",
                tool_name="tool_a",
                tool_sha256="sha-3a",
                read_date=first,
                observed_at=first,
                source="test",
            ),
            McpToolListSnapshot(
                server_id="srv-3",
                tool_name="tool_a",
                tool_sha256="sha-3b",
                read_date=second,
                observed_at=second,
                source="test",
            ),
            McpToolListSnapshot(
                server_id="srv-3",
                tool_name="tool_a",
                tool_sha256="sha-3c",
                read_date=third,
                observed_at=third,
                source="test",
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
    response = client.get("/api/tools/sha-churn")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["servers_analyzed"] == 3, body
    assert body["churned_servers"] == 2, body
    assert sum(item["count"] for item in body["bucket_histogram"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)