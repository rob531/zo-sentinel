from __future__ import annotations

import sys
from datetime import date, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpHandshakeReading, McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    read_date = date.today() - timedelta(days=1)
    s = TestingSession()
    try:
        s.add(McpHandshakeReading(server_id="srv-drift", read_date=read_date, tool_count=12))
        s.add(McpHandshakeReading(server_id="srv-match", read_date=read_date, tool_count=7))

        for index in range(5):
            s.add(
                McpToolListSnapshot(
                    server_id="srv-drift",
                    read_date=read_date,
                    tool_name=f"drift-tool-{index}",
                )
            )
        for index in range(7):
            s.add(
                McpToolListSnapshot(
                    server_id="srv-match",
                    read_date=read_date,
                    tool_name=f"match-tool-{index}",
                )
            )
        for index in range(3):
            s.add(
                McpToolListSnapshot(
                    server_id="srv-empty",
                    read_date=read_date,
                    tool_name=f"empty-tool-{index}",
                )
            )
        s.commit()
    finally:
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
    response = client.get(
        "/api/handshake/tool-count-drift",
        params={"days": 30},
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert body["server_id"] is None, body
    assert len(body["rows"]) == 2, body
    assert body["drifted_count"] == 1, body
    assert body["total_pairs"] == 2, body

    rows = {row["server_id"]: row for row in body["rows"]}
    assert "srv-empty" not in rows, body
    assert rows["srv-drift"]["handshake_tool_count"] == 12, body
    assert rows["srv-drift"]["snapshot_tool_count"] == 5, body
    assert rows["srv-drift"]["delta"] == -7, body
    assert rows["srv-drift"]["drifted"] is True, body
    assert rows["srv-match"]["handshake_tool_count"] == 7, body
    assert rows["srv-match"]["snapshot_tool_count"] == 7, body
    assert rows["srv-match"]["delta"] == 0, body
    assert rows["srv-match"]["drifted"] is False, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)