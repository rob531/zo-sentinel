"""Acceptance self-test for handshake_tool_count_band_api."""
from __future__ import annotations

import sys
from datetime import date


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        for index, tool_count in enumerate((0, 3, 12, 40, 120)):
            session.add(
                McpHandshakeReading(
                    server_id=f"handshake-test-{index}",
                    read_date=date.today(),
                    tool_count=tool_count,
                    init_status="ok",
                    tools_status="ok",
                )
            )
        session.commit()
    finally:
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
    response = client.get("/api/handshake/tool-count-bands")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["total_rows"] == 5, body
    bands = {band["band"]: band["count"] for band in body["bands"]}
    assert bands["51+"] == 1, body
    assert bands["1-5"] == 1, body
    assert body["max_tool_count"] == 120, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)