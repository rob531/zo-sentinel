"""Acceptance self-test for the tool snapshot SHA duplicate-rate API."""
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

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = testing_session()
    try:
        session.add(
            McpToolListSnapshot(
                read_date="2025-01-01",
                server_id="srv-old",
                tool_name="old_tool",
                tool_sha256="sha-old",
                source="test",
            )
        )
        session.add_all(
            [
                McpToolListSnapshot(
                    read_date="2025-01-02",
                    server_id="srv1",
                    tool_name="alpha",
                    tool_sha256="sha-alpha",
                    source="test",
                ),
                McpToolListSnapshot(
                    read_date="2025-01-02",
                    server_id="srv2",
                    tool_name="alpha_copy",
                    tool_sha256="sha-alpha",
                    source="test",
                ),
                McpToolListSnapshot(
                    read_date="2025-01-02",
                    server_id="srv3",
                    tool_name="alpha_copy_2",
                    tool_sha256="sha-alpha",
                    source="test",
                ),
                McpToolListSnapshot(
                    read_date="2025-01-02",
                    server_id="srv1",
                    tool_name="beta",
                    tool_sha256="sha-beta",
                    source="test",
                ),
                McpToolListSnapshot(
                    read_date="2025-01-02",
                    server_id="srv2",
                    tool_name="gamma",
                    tool_sha256="sha-gamma",
                    source="test",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    with TestClient(app) as client:
        response = client.get(
            "/api/tool-snapshots/sha-dup-rate",
            params={"read_date": "2025-01-02"},
        )
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["total_tools"] == 5, body
    assert body["distinct_sha256"] == 3, body
    assert 0.0 <= body["duplicate_ratio"] <= 1.0, body

    duplicate = next(
        item for item in body["top_duplicates"] if item["tool_sha256"] == "sha-alpha"
    )
    assert duplicate["count"] == 3, body
    assert set(duplicate["server_ids"]) == {"srv1", "srv2", "srv3"}, body
    assert len(duplicate["tool_names"]) == 3, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)