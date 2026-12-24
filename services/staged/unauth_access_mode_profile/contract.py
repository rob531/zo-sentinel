"""Acceptance self-test for the unauth_access_mode_profile service."""

from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, MetaData, Table, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpUnauthAccess

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    columns = []
    for column in McpUnauthAccess.__table__.columns:
        columns.append(
            Column(
                column.name,
                column.type,
                nullable=column.nullable,
                default=column.default,
                server_default=column.server_default,
            )
        )
    Table("mcp_unauth_access", MetaData(), *columns).create(eng)

    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    rows = [
        ("srv-1", "public", "registry"),
        ("srv-1", "authenticated", "registry"),
        ("srv-2", "public", "registry"),
        ("srv-3", "restricted", "scan"),
        ("srv-4", "authenticated", "scan"),
    ]
    for server_id, mode, source in rows:
        db = TestingSession()
        try:
            db.add(
                McpUnauthAccess(
                    server_id=server_id,
                    unauth_access=mode,
                    source=source,
                )
            )
            db.commit()
        finally:
            db.close()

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
    response = client.get("/api/unauth-access/mode-profile")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["total_rows"] == 5, body
    assert body["servers"] == 4, body
    assert len(body["by_mode"]) == 3, body
    assert {group["mode"] for group in body["by_mode"]} == {
        "public",
        "authenticated",
        "restricted",
    }, body
    assert body["multi_mode_servers"] == 1, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)