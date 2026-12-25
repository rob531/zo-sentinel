from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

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
            McpToolListSnapshot(
                read_date="2024-01-01",
                server_id="server-1",
                tool_name="read_file",
            ),
            McpToolListSnapshot(
                read_date="2024-01-01",
                server_id="server-2",
                tool_name="write_file",
            ),
            McpToolListSnapshot(
                read_date="2024-01-01",
                server_id="server-3",
                tool_name="list_dir",
            ),
            McpToolListSnapshot(
                read_date="2024-01-01",
                server_id="server-4",
                tool_name="fetch",
            ),
        ]
    )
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

    client = TestClient(app)
    response = client.get("/api/tool-snapshots/tool-name-prefix")
    assert response.status_code == 200, response.text

    body = response.json()
    prefixes = {item["prefix"]: item for item in body["prefixes"]}
    assert prefixes["read"]["observations"] == 1, body
    assert prefixes["write"]["observations"] == 1, body
    assert body["total_observations"] == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)