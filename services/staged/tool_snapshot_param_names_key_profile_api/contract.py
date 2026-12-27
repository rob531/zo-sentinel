"""Contract self-test for the tool snapshot parameter-name key profile API."""
from __future__ import annotations

import json
import sys
from datetime import date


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

    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                read_date=date.today(),
                server_id="server-a",
                tool_name="tool_one",
                param_names=json.dumps({"alpha": 1, "beta": 2}),
            ),
            McpToolListSnapshot(
                id=2,
                read_date=date.today(),
                server_id="server-a",
                tool_name="tool_two",
                param_names=json.dumps({"beta": 2, "alpha": 1}),
            ),
            McpToolListSnapshot(
                id=3,
                read_date=date.today(),
                server_id="server-b",
                tool_name="tool_three",
                param_names=json.dumps({"alpha": 1}),
            ),
            McpToolListSnapshot(
                id=4,
                read_date=date.today(),
                server_id="server-b",
                tool_name="tool_four",
                param_names=None,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/tool-snapshots/param-names-key-profile")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sampled"] == 4, body

    profiles = body["profiles"]
    empty_profile = next(profile for profile in profiles if profile["signature"] == "")
    assert empty_profile["count"] == 1, body

    two_key_profile = next(
        profile for profile in profiles if profile["signature"] == "alpha,beta"
    )
    assert two_key_profile["count"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)