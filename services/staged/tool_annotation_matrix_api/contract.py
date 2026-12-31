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
                server_id="srv1",
                tool_name="alpha",
                annotations={"readOnlyHint": True},
                read_date="2026-01-01",
            ),
            McpToolListSnapshot(
                server_id="srv1",
                tool_name="beta",
                annotations={"readOnlyHint": True, "destructiveHint": True},
                read_date="2026-01-01",
            ),
            McpToolListSnapshot(
                server_id="srv2",
                tool_name="gamma",
                annotations={"destructiveHint": True},
                read_date="2026-01-01",
            ),
            McpToolListSnapshot(
                server_id="srv2",
                tool_name="delta",
                annotations={"readOnlyHint": True},
                read_date="2026-01-01",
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
    response = client.get("/api/tools/annotation-matrix")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["tool_count"] == 4, body
    assert body["server_count"] == 2, body
    assert body["generated_at"], body

    annotations = {item["key"]: item for item in body["annotations"]}
    assert "readOnlyHint" in annotations, body
    assert "destructiveHint" in annotations, body

    read_only = annotations["readOnlyHint"]
    assert read_only["tool_count"] == 3, body
    assert read_only["server_count"] == 2, body

    destructive = annotations["destructiveHint"]
    assert destructive["tool_count"] == 2, body
    assert destructive["server_count"] == 2, body

    assert 0.0 <= read_only["tool_pct"] <= 1.0, body
    assert 0.0 <= destructive["tool_pct"] <= 1.0, body
    assert abs(read_only["tool_pct"] - 0.75) < 1e-9, body
    assert abs(destructive["tool_pct"] - 0.5) < 1e-9, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)