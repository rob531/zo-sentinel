"""Acceptance self-test for the registry handshake name mismatch API."""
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
    from app.models import Base, McpHandshakeReading, McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    now = datetime.now(timezone.utc)
    session.add(McpServerRegistry(
        server_id="srv1",
        name="Acme Tool",
        registry_source="community",
    ))
    session.add(McpServerRegistry(
        server_id="srv2",
        name="Beta Service",
        registry_source="community",
    ))
    session.add(McpServerRegistry(
        server_id="srv3",
        name="Gamma Tool",
        registry_source="official",
    ))
    session.add(McpHandshakeReading(
        server_id="srv1",
        server_name="acme tool ",
        read_date=now,
    ))
    session.add(McpHandshakeReading(
        server_id="srv2",
        server_name="Totally Different",
        read_date=now,
    ))
    session.add(McpHandshakeReading(
        server_id="srv3",
        server_name=None,
        read_date=now,
    ))
    session.commit()
    session.close()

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
    response = client.get("/api/registry/handshake-name-mismatch")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["servers_compared"] == 3, body
    assert body["mismatch_count"] == 2, body
    assert any(item["server_id"] == "srv2" for item in body["mismatches"]), body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)