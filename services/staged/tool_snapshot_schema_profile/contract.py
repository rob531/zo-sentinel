"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate runs this file in
an isolated subprocess, and a zero exit proves the service mounts, serves 200,
and returns the expected body through its real data layer, overridden to an
in-memory SQLite store for hermeticity.

It must FAIL LOUD: an import or runtime problem is a failure, not a silent skip.

Run: python -m services.staged.tool_snapshot_schema_profile.contract
     -> prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, Integer, JSON, MetaData, String, Table, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from .logic import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata = MetaData()
    snapshots = Table(
        "mcp_tool_list_snapshots",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("server_id", String(128), nullable=False),
        Column("read_date", String(10)),
        Column("tool_name", String(256), nullable=False),
        Column("title", String(512)),
        Column("description", String),
        Column("param_names", JSON),
        Column("annotations", JSON),
        Column("tool_sha256", String(64)),
        Column("source", String(64)),
        Column("observed_at", String),
    )
    metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    session = TestingSession()
    session.execute(
        snapshots.insert(),
        [
            {
                "id": 1,
                "server_id": "srv1",
                "read_date": "2026-01-01",
                "tool_name": "search",
                "title": "Search",
                "description": "Search tool",
                "param_names": {
                    "query": "string",
                    "limit": "integer",
                    "offset": "integer",
                },
                "annotations": {"scope": "read", "risk": "low"},
                "tool_sha256": "shared-sha",
                "source": "registry",
                "observed_at": "2026-01-01T00:00:00Z",
            },
            {
                "id": 2,
                "server_id": "srv2",
                "read_date": "2026-01-01",
                "tool_name": "search",
                "title": "Search",
                "description": "Search tool",
                "param_names": {"query": "string"},
                "annotations": {"scope": "write"},
                "tool_sha256": "shared-sha",
                "source": "registry",
                "observed_at": "2026-01-01T00:00:00Z",
            },
            {
                "id": 3,
                "server_id": "srv3",
                "read_date": "2026-01-01",
                "tool_name": "fetch",
                "title": "Fetch",
                "description": "Fetch tool",
                "param_names": {"url": "string"},
                "annotations": {},
                "tool_sha256": "unique-sha-1",
                "source": "catalog",
                "observed_at": "2026-01-01T00:00:00Z",
            },
            {
                "id": 4,
                "server_id": "srv4",
                "read_date": "2026-01-01",
                "tool_name": "ping",
                "title": "Ping",
                "description": "Ping tool",
                "param_names": None,
                "annotations": None,
                "tool_sha256": "unique-sha-2",
                "source": "catalog",
                "observed_at": "2026-01-01T00:00:00Z",
            },
        ],
    )
    session.commit()
    session.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = _override

    response = TestClient(that_app).get("/api/tools/schema-profile")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["tools_observed"] == 4, body
    assert body["duplicate_tool_sha256"] == 1, body
    assert body["empty_param_tools"] == 1, body
    search = next(item for item in body["top_tools"] if item["tool_name"] == "search")
    assert search["max_param_count"] == 3, body
    assert search["server_count"] == 2, body
    assert search["annotation_keys"] == ["risk", "scope"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)