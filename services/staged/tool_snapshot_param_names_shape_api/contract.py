"""Acceptance self-test for the tool snapshot parameter-name shape API."""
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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    read_date = datetime.now(timezone.utc)
    session = testing_session()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv-1",
                tool_name="tool_one",
                param_names=["a"],
                read_date=read_date,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv-1",
                tool_name="tool_two",
                param_names=["a", "b"],
                read_date=read_date,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv-1",
                tool_name="tool_empty_one",
                param_names=[],
                read_date=read_date,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv-1",
                tool_name="tool_empty_two",
                param_names=[],
                read_date=read_date,
            ),
            McpToolListSnapshot(
                id=5,
                server_id="srv-1",
                tool_name="tool_null",
                param_names=None,
                read_date=read_date,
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

    client = TestClient(app)
    response = client.get("/api/tool-snapshots/param-names-shape")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 5, body
    assert body["with_params"] == 2, body
    assert body["without_params"] == 3, body
    assert body["distinct_tools_without_params"] == 3, body
    assert any(
        bucket["bucket"] == "0" for bucket in body["param_count_buckets"]
    ), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)