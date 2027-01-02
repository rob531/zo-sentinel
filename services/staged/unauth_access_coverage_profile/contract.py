from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry, McpUnauthAccess

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add_all(
        [
            McpServerRegistry(
                server_id="srv1",
                name="A",
                risk_tier="HIGH",
                registry_source="source-a",
            ),
            McpServerRegistry(
                server_id="srv2",
                name="B",
                risk_tier="LOW",
                registry_source="source-b",
            ),
            McpServerRegistry(
                server_id="srv3",
                name="C",
                risk_tier="MEDIUM",
                registry_source="source-c",
            ),
            McpServerRegistry(
                server_id="srv4",
                name="D",
                risk_tier="HIGH",
                registry_source="source-a",
            ),
            McpServerRegistry(
                server_id="srv5",
                name="E",
                risk_tier="LOW",
                registry_source="source-b",
            ),
        ]
    )
    s.add_all(
        [
            McpUnauthAccess(
                server_id="srv1",
                source="source-a",
                unauth_access="enabled",
                url="https://srv1.example",
            ),
            McpUnauthAccess(
                server_id="srv2",
                source="source-b",
                unauth_access="disabled",
                url="https://srv2.example",
            ),
            McpUnauthAccess(
                server_id="srv3",
                source="source-c",
                unauth_access="enabled",
                url="https://srv3.example",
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
    route_paths = [getattr(route, "path", "") for route in router.routes]
    if any(path.startswith("/api/") for path in route_paths):
        app.include_router(router)
    else:
        app.include_router(router, prefix="/api")
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/unauth/access-coverage")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_servers"] == 5, body
    assert body["covered_servers"] == 3, body

    expected_sources = {"source-a", "source-b", "source-c"}
    actual_sources = {entry["source"] for entry in body["by_source"]}
    assert actual_sources == expected_sources, body
    assert len(body["by_source"]) == len(expected_sources), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)