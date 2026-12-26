from __future__ import annotations

import sys
from datetime import date, datetime, timezone


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpHandshakeReading

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine)
    testing_session = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    read_date_type = McpHandshakeReading.__table__.c.read_date.type
    read_date = (
        datetime.now(timezone.utc)
        if read_date_type.__class__.__name__ == "DateTime"
        else date.today()
    )

    session = testing_session()
    try:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    read_date=read_date,
                    server_id="srv1",
                    capabilities={"tools": {}, "resources": {}},
                    tool_count=1,
                ),
                McpHandshakeReading(
                    id=2,
                    read_date=read_date,
                    server_id="srv2",
                    capabilities={"tools": {}},
                    tool_count=0,
                ),
                McpHandshakeReading(
                    id=3,
                    read_date=read_date,
                    server_id="srv3",
                    capabilities=None,
                    tool_count=0,
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get("/api/handshake/capability-key-profile")
        assert response.status_code == 200, response.text

        body = response.json()
        assert body["total_servers"] == 3, body
        keys = {item["key"]: item for item in body["keys"]}
        assert "tools" in keys, body
        assert keys["tools"]["server_count"] == 2, body
        assert body["generated_at"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)