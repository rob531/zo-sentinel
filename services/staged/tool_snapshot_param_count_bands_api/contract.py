from __future__ import annotations

import sys


def run() -> bool:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    read_date = datetime.now(timezone.utc)
    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                server_id="server-0",
                read_date=read_date,
                tool_name="tool-0",
                param_names=[],
            ),
            McpToolListSnapshot(
                server_id="server-1",
                read_date=read_date,
                tool_name="tool-1",
                param_names=["first"],
            ),
            McpToolListSnapshot(
                server_id="server-3",
                read_date=read_date,
                tool_name="tool-3",
                param_names=["first", "second", "third"],
            ),
            McpToolListSnapshot(
                server_id="server-6",
                read_date=read_date,
                tool_name="tool-6",
                param_names=["one", "two", "three", "four", "five", "six"],
            ),
            McpToolListSnapshot(
                server_id="server-null",
                read_date=read_date,
                tool_name="tool-null",
                param_names=None,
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
    response = client.get("/api/tool-snapshots/param-count-bands")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["bands"] == ["0", "1-2", "3-5", "6-10", ">10"], body

    rows = body["rows"]
    assert len(rows) == 5, body
    assert sum(row["snapshots"] for row in rows) == 5, body
    assert next(row for row in rows if row["band"] == "0")["snapshots"] == 2, body
    assert {row["band"] for row in rows} == set(body["bands"]), body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)