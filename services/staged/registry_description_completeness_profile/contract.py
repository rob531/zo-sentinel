"""Acceptance self-test for the registry description completeness service."""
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

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TestingSession()
    s.add(
        McpServerRegistry(
            server_id="srv1",
            name="Missing description",
            registry_source="source-a",
            url="https://example.com/srv1",
            description=None,
            risk_tier="HIGH",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv2",
            name="Short description",
            registry_source="source-a",
            url="https://example.com/srv2",
            description="0123456789",
            risk_tier="LOW",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv3",
            name="Medium description",
            registry_source="source-b",
            url="https://example.com/srv3",
            description="x" * 500,
            risk_tier="MEDIUM",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv4",
            name="Missing URL",
            registry_source="source-b",
            url=None,
            description="x" * 1001,
            risk_tier="HIGH",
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

    client = TestClient(app)
    response = client.get("/api/registry/description-completeness")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_servers"] == 4, body
    assert body["description_missing"] == 1, body
    assert body["url_missing"] == 1, body
    assert body["name_missing"] == 0, body
    assert len(body["by_length_bucket"]) >= 3, body
    assert sum(item["count"] for item in body["by_length_bucket"]) >= 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)