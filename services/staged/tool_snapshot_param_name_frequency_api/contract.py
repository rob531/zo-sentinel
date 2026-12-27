"""Acceptance self-test for the tool snapshot parameter-name frequency API."""
from __future__ import annotations

import sys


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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv1",
                read_date="2026-01-01T00:00:00Z",
                tool_name="tool_one",
                param_names=["shared", "alpha"],
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv2",
                read_date="2026-01-02T00:00:00Z",
                tool_name="tool_two",
                param_names=["shared", "beta"],
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv3",
                read_date="2026-01-03T00:00:00Z",
                tool_name="tool_three",
                param_names=["gamma"],
            ),
        ]
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/tool-snapshots/param-names")
        assert response.status_code == 200, response.text

        body = response.json()
        assert body["total_snapshots"] == 3, body
        assert body["params"], body
        assert body["params"][0]["param"] == "shared", body
        assert body["params"][0]["snapshots"] == 2, body
        assert body["params"][0]["distinct_servers"] == 2, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)