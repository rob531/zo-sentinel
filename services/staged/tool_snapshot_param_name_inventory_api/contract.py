"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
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
            read_date=datetime.now(timezone.utc),
            tool_name="alpha",
            param_names=["query"],
        )
    )
    s.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv2",
            read_date=datetime.now(timezone.utc),
            tool_name="beta",
            param_names=["query"],
        )
    )
    s.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv1",
            read_date=datetime.now(timezone.utc),
            tool_name="alpha",
            param_names=["query"],
        )
    )
    s.add(
        McpToolListSnapshot(
            id=4,
            server_id="srv3",
            read_date=datetime.now(timezone.utc),
            tool_name="gamma",
            param_names=None,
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
    r = c.get("/api/tool-snapshots/param-name-inventory")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["distinct_params"] == 1, body
    assert body["params"][0]["name"] == "query", body
    assert body["params"][0]["tools"] == 2, body
    assert body["total_tools"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)