"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate)."""
from __future__ import annotations

import sys
from datetime import datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv1",
                tool_name="alpha",
                read_date=now,
                param_names=["shared", "only_alpha"],
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv1",
                tool_name="beta",
                read_date=now,
                param_names=["shared"],
                observed_at=now,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv2",
                tool_name="gamma",
                read_date=now,
                param_names=["shared", "only_gamma"],
                observed_at=now,
            ),
        ]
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
    response = client.get("/api/tool-snapshots/param-names")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tools_with_params"] == 3, body
    assert body["distinct_params"] == 3, body
    counts = {item["param"]: item["tools"] for item in body["params"]}
    assert counts["shared"] == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)