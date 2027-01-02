"""Acceptance self-test for the description length bands service."""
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
    session.add(McpServerRegistry(server_id="length-0", description=""))
    session.add(McpServerRegistry(server_id="length-30", description="x" * 30))
    session.add(McpServerRegistry(server_id="length-120", description="x" * 120))
    session.add(McpServerRegistry(server_id="length-null", description=None))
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

    response = TestClient(app).get("/api/registry/description-length-bands")
    assert response.status_code == 200, response.text
    body = response.json()

    bands = {item["band"]: item["count"] for item in body["bands"]}
    assert bands["0"] == 1, body
    assert body["missing"] == 1, body
    assert body["server_count"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)