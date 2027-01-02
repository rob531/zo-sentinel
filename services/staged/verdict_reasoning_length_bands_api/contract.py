"""Acceptance self-test for the verdict reasoning length bands API."""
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
            server_id="srv-length-1",
            name="Length One",
            verdict="SAFE",
            verdict_reasoning=None,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-length-2",
            name="Length Two",
            verdict="SAFE",
            verdict_reasoning="x" * 50,
        )
    )
    session.add(
        McpServerRegistry(
            server_id="srv-length-3",
            name="Length Three",
            verdict="RISKY",
            verdict_reasoning="x" * 300,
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
    assert body["total"] == 3, body
    assert body["null_count"] == 1, body
    assert body["verdict_breakdown"] == {"SAFE": 2, "RISKY": 1}, body

    bands = {band["band"]: band["count"] for band in body["bands"]}
    assert bands.get("0") == 1, body
    assert bands.get("1-200") == 1, body
    assert bands.get("201-500") == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)