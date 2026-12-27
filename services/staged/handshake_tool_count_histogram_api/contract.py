from __future__ import annotations

import sys


def run() -> bool:
    from datetime import date, datetime, timezone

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
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        observed_at = datetime.now(timezone.utc)
        session.add_all(
            [
                McpHandshakeReading(
                    server_id="srv-1",
                    tool_count=0,
                    read_date=date.today(),
                    observed_at=observed_at,
                ),
                McpHandshakeReading(
                    server_id="srv-2",
                    tool_count=3,
                    read_date=date.today(),
                    observed_at=observed_at,
                ),
                McpHandshakeReading(
                    server_id="srv-3",
                    tool_count=12,
                    read_date=date.today(),
                    observed_at=observed_at,
                ),
                McpHandshakeReading(
                    server_id="srv-4",
                    tool_count=250,
                    read_date=date.today(),
                    observed_at=observed_at,
                ),
            ]
        )
        session.commit()
    finally:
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
    response = client.get("/api/handshake/tool-count-histogram")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert body["total"] == 4, body
    assert body["servers_with_readings"] == 4, body

    non_zero_bands = [band for band in body["bands"] if band["count"] > 0]
    assert len(non_zero_bands) == 4, body
    assert {band["band"]: band["count"] for band in non_zero_bands} == {
        "0": 1,
        "1-5": 1,
        "6-20": 1,
        "100+": 1,
    }, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)