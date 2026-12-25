"""Acceptance self-test for the tool snapshot parameter-name coverage service."""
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
    from app.models import Base, McpServerRegistry, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="srv1", name="A", risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv2", name="B", risk_tier="LOW"))
    session.add(
        McpToolListSnapshot(
            id=1,
            server_id="srv1",
            read_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
            tool_name="search",
            title="Search",
            description="Search tool",
            param_names=["query", "limit"],
            annotations={},
            tool_sha256="sha-1",
            source="test",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=2,
            server_id="srv1",
            read_date=datetime(2025, 1, 2, tzinfo=timezone.utc),
            tool_name="search_v2",
            title="Search v2",
            description="Search tool",
            param_names=["query", "offset"],
            annotations={},
            tool_sha256="sha-2",
            source="test",
        )
    )
    session.add(
        McpToolListSnapshot(
            id=3,
            server_id="srv2",
            read_date=datetime(2025, 1, 3, tzinfo=timezone.utc),
            tool_name="lookup",
            title="Lookup",
            description="Lookup tool",
            param_names=["query"],
            annotations={},
            tool_sha256="sha-3",
            source="test",
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)
    response = client.get("/api/tool-snapshot/param-name-coverage")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == {"total_param_names", "names"}, body
    assert isinstance(body["total_param_names"], int), body
    assert isinstance(body["names"], list), body

    query = next(
        (item for item in body["names"] if item["param_name"] == "query"),
        None,
    )
    assert query is not None, body
    assert set(query) == {
        "param_name",
        "server_count",
        "snapshot_count",
        "last_seen",
    }, query
    assert query["server_count"] == 2, query
    assert query["snapshot_count"] == 3, query
    assert isinstance(query["last_seen"], str), query
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)