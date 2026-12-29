"""Acceptance self-test for the registry verdict reasoning length band API."""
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
    session.add(
        McpServerRegistry(
            server_id="reasoning-null",
            verdict="ALLOW",
            verdict_reasoning=None,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="reasoning-empty",
            verdict="ALLOW",
            verdict_reasoning="",
        )
    )
    session.add(
        McpServerRegistry(
            server_id="reasoning-short",
            verdict="BLOCK",
            verdict_reasoning="x" * 30,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="reasoning-long",
            verdict="BLOCK",
            verdict_reasoning="y" * 300,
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
    response = client.get("/api/registry/verdict-reasoning-length-bands")
    assert response.status_code == 200, response.text
    body = response.json()

    bands = body["bands"]
    assert sum(item["count"] for item in bands) == 4, body
    assert next(item["count"] for item in bands if item["band"] == "empty") == 2, body

    by_verdict = {item["verdict"]: item["count"] for item in body["by_verdict"]}
    assert by_verdict == {"ALLOW": 2, "BLOCK": 2}, body
    assert body["total"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)