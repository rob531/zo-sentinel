"""Acceptance self-test for the registry source description length API."""

from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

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
            McpServerRegistry(
                server_id="srv-1",
                name="Server 1",
                registry_source="source-a",
                description="alpha",
                url="https://example.test/srv-1",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-2",
                name="Server 2",
                registry_source="source-a",
                description=None,
                url="https://example.test/srv-2",
                risk_tier="HIGH",
            ),
            McpServerRegistry(
                server_id="srv-3",
                name="Server 3",
                registry_source="source-a",
                description="",
                url="https://example.test/srv-3",
                risk_tier="LOW",
            ),
            McpServerRegistry(
                server_id="srv-4",
                name="Server 4",
                registry_source="source-b",
                description="bravo",
                url="https://example.test/srv-4",
                risk_tier="MEDIUM",
            ),
            McpServerRegistry(
                server_id="srv-5",
                name="Server 5",
                registry_source="source-b",
                description="charlie",
                url="https://example.test/srv-5",
                risk_tier="LOW",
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
    response = client.get("/api/registry/description-length")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 5, body
    assert body["total_sources"] == 2, body

    source_a = next(
        source
        for source in body["sources"]
        if source["registry_source"] == "source-a"
    )
    assert source_a["empty_description_count"] == 2, body
    assert isinstance(source_a["median_description_length"], (int, float)), body
    assert source_a["avg_description_length"] == round(
        source_a["avg_description_length"], 1
    ), body
    assert len(source_a["longest"]) <= 3, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)