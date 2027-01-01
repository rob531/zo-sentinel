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

    s = TestingSession()
    s.add(
        McpToolListSnapshot(
            server_id="srv1",
            read_date="2026-01-01",
            tool_name="tool_a",
            param_names=["a", "b"],
        )
    )
    s.add(
        McpToolListSnapshot(
            server_id="srv1",
            read_date="2026-01-01",
            tool_name="tool_b",
            param_names=["a", "c"],
        )
    )
    s.add(
        McpToolListSnapshot(
            server_id="srv2",
            read_date="2026-01-01",
            tool_name="tool_c",
            param_names=["b"],
        )
    )
    s.commit()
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
    response = client.get("/api/tools/param-name-mix")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["param_names"] == 3, body
    assert body["tools"] == 3, body
    assert body["top_params"][0]["name"] == "a", body
    assert body["top_params"][0]["count"] == 2, body
    assert body["median_params_per_tool"] == 2.0, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)