from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpServerRegistry

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.add(McpServerRegistry(server_id="srv-0", scan_count=0, risk_tier="CRITICAL"))
    session.add(McpServerRegistry(server_id="srv-1", scan_count=1, risk_tier="HIGH"))
    session.add(McpServerRegistry(server_id="srv-5", scan_count=5, risk_tier="MEDIUM"))
    session.add(McpServerRegistry(server_id="srv-12", scan_count=12, risk_tier="LOW"))
    session.commit()
    session.close()

    def override_get_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    client = TestClient(that_app)
    response = client.get("/api/registry/scan-count-bands")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_servers"] == 4, body

    bands = {item["band"]: item for item in body["bands"]}
    assert bands["0"]["count"] == 1, body
    assert bands["10+"]["count"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)