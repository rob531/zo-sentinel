from __future__ import annotations

import sys
from datetime import datetime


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
    session.add_all(
        [
            McpHandshakeReading(
                id=1,
                read_date=datetime(2024, 1, 1),
                server_id="srv-1",
                tool_count=0,
                init_status="success",
                source="test",
            ),
            McpHandshakeReading(
                id=2,
                read_date=datetime(2024, 1, 2),
                server_id="srv-2",
                tool_count=3,
                init_status="success",
                source="test",
            ),
            McpHandshakeReading(
                id=3,
                read_date=datetime(2024, 1, 3),
                server_id="srv-3",
                tool_count=12,
                init_status="success",
                source="test",
            ),
            McpHandshakeReading(
                id=4,
                read_date=datetime(2024, 1, 4),
                server_id="srv-4",
                tool_count=40,
                init_status="success",
                source="test",
            ),
            McpHandshakeReading(
                id=5,
                read_date=datetime(2024, 1, 5),
                server_id="srv-5",
                tool_count=90,
                init_status="success",
                source="test",
            ),
            McpHandshakeReading(
                id=6,
                read_date=datetime(2024, 1, 6),
                server_id="srv-6",
                tool_count=None,
                init_status="success",
                source="test",
            ),
            McpHandshakeReading(
                id=7,
                read_date=datetime(2024, 1, 7),
                server_id="srv-7",
                tool_count=12,
                init_status="success",
                source="test",
            ),
            McpHandshakeReading(
                id=8,
                read_date=datetime(2024, 1, 8),
                server_id="srv-8",
                tool_count=40,
                init_status="success",
                source="test",
            ),
        ]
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
    response = client.get("/api/handshake/tool-count-bands")
    assert response.status_code == 200, response.text

    body = response.json()
    assert set(body) == {"bands", "total_readings", "total_servers"}, body
    assert body["total_readings"] == 8, body
    assert isinstance(body["total_servers"], int), body
    assert isinstance(body["bands"], list), body

    expected_order = ["0", "1-5", "6-20", "21-50", "51+", "unknown"]
    assert [band["band"] for band in body["bands"]] == expected_order, body

    for band in body["bands"]:
        assert set(band) == {"band", "readings", "servers", "last_seen"}, band

    counts = {band["band"]: band["readings"] for band in body["bands"]}
    assert counts["1-5"] == 1, body
    assert counts["unknown"] == 1, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)