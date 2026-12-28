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
    from app.models import McpToolListSnapshot

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    session = TestingSession()
    try:
        row_id = 1
        for server_id, tool_count in (("srv-1", 1), ("srv-2", 3), ("srv-3", 7)):
            for tool_index in range(tool_count):
                session.add(
                    McpToolListSnapshot(
                        id=row_id,
                        server_id=server_id,
                        read_date=datetime(2024, 1, 1),
                        tool_name=f"{server_id}-tool-{tool_index + 1}",
                        param_names=[],
                        annotations={},
                    )
                )
                row_id += 1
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
    response = client.get("/api/tool-snapshots/tool-count")
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["servers"] == 3, body
    buckets = {item["bucket"]: item["count"] for item in body["tool_count_buckets"]}
    assert buckets.get("2-5") == 1, body
    assert buckets.get("6-15") == 1, body
    assert body["distinct_tools"] == 11, body
    assert isinstance(body["avg_params_per_tool"], float), body
    assert body["avg_params_per_tool"] >= 0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)