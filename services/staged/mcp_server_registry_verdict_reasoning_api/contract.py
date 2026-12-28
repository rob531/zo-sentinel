"""Acceptance self-test for the MCP server registry verdict reasoning coverage API."""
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
            name="Reasoned server",
            registry_source="test",
            url="https://example.test/srv1",
            description="A server with verdict reasoning.",
            trust_score=90.0,
            verdict="ALLOW",
            verdict_reasoning="The server passed the configured assessment.",
            confidence=0.9,
            risk_tier="LOW",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv2",
            name="Empty reasoning server",
            registry_source="test",
            url="https://example.test/srv2",
            description="A server without populated verdict reasoning.",
            trust_score=50.0,
            verdict="REVIEW",
            verdict_reasoning="",
            confidence=0.5,
            risk_tier="MEDIUM",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv3",
            name="Unassessed server",
            registry_source="test",
            url="https://example.test/srv3",
            description="A server with missing confidence and reasoning.",
            trust_score=10.0,
            verdict="BLOCK",
            verdict_reasoning=None,
            confidence=None,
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
    response = client.get("/api/registry/verdict-reasoning-coverage")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total"] == 3, body
    assert body["without_reasoning"] == 2, body
    assert 0 <= body["coverage_ratio"] <= 1, body
    assert body["with_reasoning"] == 1, body
    assert body["missing_confidence"] == 1, body
    assert len(body["by_verdict"]) == 3, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)