"""Acceptance self-test for verdict_reasoning_length_api."""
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
            server_id="srv-high-1",
            name="High One",
            verdict="HIGH",
            verdict_reasoning="abc",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv-high-2",
            name="High Two",
            verdict="HIGH",
            verdict_reasoning=None,
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv-low-1",
            name="Low One",
            verdict="LOW",
            verdict_reasoning="hello world",
        )
    )
    s.add(
        McpServerRegistry(
            server_id="srv-unscored",
            name="Unscored",
            verdict=None,
            verdict_reasoning=None,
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
    response = client.get("/api/registry/verdict-reasoning-length")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["unscored"] == 1, body
    by_verdict = {entry["verdict"]: entry for entry in body["by_verdict"]}
    assert set(by_verdict) == {"HIGH", "LOW"}, body

    high = by_verdict["HIGH"]
    assert high["servers"] == 2, body
    assert high["with_reasoning"] == 1, body
    assert high["min_len"] == 3, body
    assert high["avg_len"] == 3, body
    assert high["max_len"] == 3, body

    low = by_verdict["LOW"]
    assert low["servers"] == 1, body
    assert low["with_reasoning"] == 1, body
    assert low["min_len"] == 11, body
    assert low["avg_len"] == 11, body
    assert low["max_len"] == 11, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)