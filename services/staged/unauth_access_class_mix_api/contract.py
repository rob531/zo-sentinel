from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpUnauthAccess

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
        McpUnauthAccess(
            server_id="srv1",
            url="https://example.test/one",
            unauth_access="OPEN",
            source="registry",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="srv2",
            url="https://example.test/two",
            unauth_access="OPEN",
            source="scan",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="srv3",
            url="https://example.test/three",
            unauth_access="AUTH_REQUIRED",
            source="registry",
        )
    )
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
    response = client.get("/api/unauth-access/class-mix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 3, body

    classes = {item["unauth_access"]: item for item in body["classes"]}
    assert classes["OPEN"]["rows"] == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)