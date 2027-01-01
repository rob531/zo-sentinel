"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    base = datetime(2025, 1, 1, 0, 0, 0)
    first_seen = base
    last_seen = base + timedelta(hours=10)
    last_assessed = base + timedelta(hours=50)

    s = TestingSession()
    s.add_all(
        [
            McpServerRegistry(
                server_id="srv-a-1",
                name="A1",
                registry_source="source-a",
                first_seen=first_seen,
                last_seen=last_seen,
                last_assessed=last_assessed,
            ),
            McpServerRegistry(
                server_id="srv-a-2",
                name="A2",
                registry_source="source-a",
                first_seen=first_seen,
                last_seen=last_seen,
                last_assessed=None,
            ),
            McpServerRegistry(
                server_id="srv-b-1",
                name="B1",
                registry_source="source-b",
                first_seen=first_seen,
                last_seen=last_seen,
                last_assessed=last_assessed,
            ),
            McpServerRegistry(
                server_id="srv-b-2",
                name="B2",
                registry_source="source-b",
                first_seen=first_seen,
                last_seen=last_seen,
                last_assessed=last_assessed,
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

    c = TestClient(app)
    r = c.get("/api/registry/observation-lag")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 4, body

    source_a = next(item for item in body["sources"] if item["source"] == "source-a")
    assert source_a["never_assessed_ratio"] == 0.5, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)