"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run:  python -m services.staged.handshake_status_pair_profile.contract
"""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpServerRegistry  # noqa: F401 -- real app model roster

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE mcp_handshake_readings (
                    server_id VARCHAR NOT NULL,
                    init_status INTEGER NOT NULL,
                    tools_status INTEGER NOT NULL,
                    tool_count INTEGER NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO mcp_handshake_readings
                    (server_id, init_status, tools_status, tool_count)
                VALUES
                    (:server_id, :init_status, :tools_status, :tool_count)
                """
            ),
            [
                {
                    "server_id": "srv1",
                    "init_status": 200,
                    "tools_status": 200,
                    "tool_count": 3,
                },
                {
                    "server_id": "srv2",
                    "init_status": 200,
                    "tools_status": 200,
                    "tool_count": 4,
                },
                {
                    "server_id": "srv3",
                    "init_status": 400,
                    "tools_status": 500,
                    "tool_count": 2,
                },
            ],
        )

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
    response = client.get("/api/handshake/status-pair-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    profile = body["profile"]
    assert len(profile) == 2, body

    def is_200_pair(item: dict) -> bool:
        pair = item.get("pair")
        if isinstance(pair, dict):
            return (
                pair.get("init_status") == 200
                and pair.get("tools_status") == 200
            )
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            return pair == [200, 200] or pair == (200, 200)
        if "init_status" in item and "tools_status" in item:
            return item["init_status"] == 200 and item["tools_status"] == 200
        pair_key = item.get("pair_key")
        if isinstance(pair_key, str):
            return pair_key in {"200,200", "200:200", "200-200", "200/200"}
        return False

    pair = next((item for item in profile if is_200_pair(item)), None)
    assert pair is not None, body
    assert pair["server_count"] == 2, body
    assert body["total_readings"] == 3, body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)