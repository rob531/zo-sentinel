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
    from app.models import McpToolListSnapshot

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    first = datetime(2025, 1, 1, tzinfo=timezone.utc)
    second = datetime(2025, 1, 2, tzinfo=timezone.utc)
    third = datetime(2025, 1, 3, tzinfo=timezone.utc)
    fourth = datetime(2025, 1, 4, tzinfo=timezone.utc)
    reused_hash = "a" * 64

    session = TestingSession()
    session.add_all(
        [
            McpToolListSnapshot(
                id=1,
                server_id="srv-1",
                read_date=first,
                tool_name="old_tool",
                tool_sha256=reused_hash,
                observed_at=first,
            ),
            McpToolListSnapshot(
                id=2,
                server_id="srv-2",
                read_date=second,
                tool_name="renamed_tool",
                tool_sha256=reused_hash,
                observed_at=second,
            ),
            McpToolListSnapshot(
                id=3,
                server_id="srv-1",
                read_date=third,
                tool_name="unique_tool",
                tool_sha256="b" * 64,
                observed_at=third,
            ),
            McpToolListSnapshot(
                id=4,
                server_id="srv-2",
                read_date=fourth,
                tool_name="another_unique_tool",
                tool_sha256="c" * 64,
                observed_at=fourth,
            ),
        ]
    )
    session.commit()
    session.close()

    def override_session():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_session

    client = TestClient(app)
    response = client.get("/api/security/tool-sha-reuse")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["reuse_count"] == 1, body
    assert len(body["reused_hashes"]) == 1, body

    row = body["reused_hashes"][0]
    assert row["tool_sha256"] == reused_hash, body
    assert sorted(row["tool_names"]) == ["old_tool", "renamed_tool"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)