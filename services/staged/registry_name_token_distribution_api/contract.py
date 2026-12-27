"""Contract acceptance self-test for registry_name_token_distribution_api."""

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
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    session.add(McpServerRegistry(server_id="srv-github", name="GitHub MCP"))
    session.add(
        McpServerRegistry(
            server_id="srv-github-enterprise",
            name="GitHub Enterprise MCP",
        )
    )
    session.add(McpServerRegistry(server_id="srv-slack", name="Slack MCP"))
    session.commit()
    session.close()

    def override_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/registry/name-token-distribution")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 3, body
    assert body["distinct_tokens"] >= 2, body

    tokens = {entry["token"]: entry for entry in body["tokens"]}
    assert "github" in tokens, body
    assert tokens["github"]["servers"] == 2, body
    assert "slack" in tokens, body
    assert tokens["slack"]["servers"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)