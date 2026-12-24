"""Data and computation layer for the tool snapshot schema profile service."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Tuple

from fastapi import APIRouter, Depends
from sqlalchemy import MetaData, Table, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry  # noqa: F401


def _json_object(value: Any) -> Mapping[str, Any]:
    """Decode a JSON object, returning an empty mapping for null/invalid values."""
    if value is None:
        return {}
    if isinstance(value, Mapping):
        return value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return decoded if isinstance(decoded, Mapping) else {}
    return {}


def _snapshot_table(db: Session) -> Table:
    """Reflect the real snapshot table from the session's bound database."""
    metadata = MetaData()
    return Table(
        "mcp_tool_list_snapshots",
        metadata,
        autoload_with=db.get_bind(),
    )


def build_schema_profile(db: Session) -> Dict[str, Any]:
    """Compute schema coverage statistics from real tool snapshot rows."""
    snapshots = _snapshot_table(db)
    rows = db.execute(
        select(
            snapshots.c.id,
            snapshots.c.server_id,
            snapshots.c.tool_name,
            snapshots.c.param_names,
            snapshots.c.annotations,
            snapshots.c.tool_sha256,
            snapshots.c.source,
        )
    ).mappings().all()

    server_ids = set()
    tools_observed = 0
    empty_param_tools = 0
    by_source_counts: Dict[str, int] = {}
    sha_servers: Dict[str, set] = {}
    tool_servers: Dict[str, set] = {}
    tool_max_params: Dict[str, int] = {}
    tool_annotation_keys: Dict[str, set] = {}

    for row in rows:
        tools_observed += 1

        server_id = row["server_id"]
        if server_id is not None:
            server_ids.add(server_id)

        source = row["source"]
        source_name = source if isinstance(source, str) and source else "unknown"
        by_source_counts[source_name] = by_source_counts.get(source_name, 0) + 1

        tool_name = row["tool_name"]
        tool_name = tool_name if isinstance(tool_name, str) else ""
        if server_id is not None:
            tool_servers.setdefault(tool_name, set()).add(server_id)

        params = _json_object(row["param_names"])
        param_count = len(params)
        tool_max_params[tool_name] = max(
            param_count,
            tool_max_params.get(tool_name, 0),
        )
        if param_count == 0:
            empty_param_tools += 1

        annotations = _json_object(row["annotations"])
        tool_annotation_keys.setdefault(tool_name, set()).update(
            str(key) for key in annotations.keys()
        )

        tool_sha256 = row["tool_sha256"]
        if isinstance(tool_sha256, str) and tool_sha256:
            if server_id is not None:
                sha_servers.setdefault(tool_sha256, set()).add(server_id)

    top_tools = [
        {
            "tool_name": tool_name,
            "server_count": len(tool_servers.get(tool_name, set())),
            "max_param_count": max_param_count,
            "annotation_keys": sorted(tool_annotation_keys.get(tool_name, set())),
        }
        for tool_name, max_param_count in tool_max_params.items()
    ]
    top_tools.sort(
        key=lambda item: (
            -item["server_count"],
            -item["max_param_count"],
            item["tool_name"],
        )
    )

    duplicate_tool_sha256 = sum(
        1 for servers in sha_servers.values() if len(servers) > 1
    )

    return {
        "servers_covered": len(server_ids),
        "tools_observed": tools_observed,
        "top_tools": top_tools,
        "duplicate_tool_sha256": duplicate_tool_sha256,
        "empty_param_tools": empty_param_tools,
        "by_source": [
            {"source": source, "count": count}
            for source, count in sorted(by_source_counts.items())
        ],
    }


def get_schema_profile(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers that use a getter-style function name."""
    return build_schema_profile(db)


def compute_schema_profile(db: Session) -> Dict[str, Any]:
    """Compatibility alias for callers that use a compute-style function name."""
    return build_schema_profile(db)


router = APIRouter(prefix="/api")


@router.get("/tools/schema-profile")
def tools_schema_profile(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Return the tool snapshot schema profile."""
    return build_schema_profile(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, Integer, String, Text, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata = MetaData()
    test_snapshots = Table(
        "mcp_tool_list_snapshots",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("server_id", Integer, nullable=False),
        Column("read_date", String),
        Column("tool_name", String, nullable=False),
        Column("title", String),
        Column("description", String),
        Column("param_names", Text),
        Column("annotations", Text),
        Column("tool_sha256", String),
        Column("source", String),
        Column("observed_at", String),
    )
    metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    with SessionLocal() as session:
        session.execute(
            test_snapshots.insert(),
            [
                {
                    "id": 1,
                    "server_id": 10,
                    "read_date": "2026-01-01",
                    "tool_name": "search",
                    "title": "Search",
                    "description": "Search tool",
                    "param_names": json.dumps({"query": 1, "limit": 2, "offset": 3}),
                    "annotations": json.dumps({"scope": "read", "risk": "low"}),
                    "tool_sha256": "shared-sha",
                    "source": "registry",
                    "observed_at": "2026-01-01T00:00:00Z",
                },
                {
                    "id": 2,
                    "server_id": 20,
                    "read_date": "2026-01-01",
                    "tool_name": "search",
                    "title": "Search",
                    "description": "Search tool",
                    "param_names": json.dumps({"query": 1}),
                    "annotations": json.dumps({"scope": "write"}),
                    "tool_sha256": "shared-sha",
                    "source": "registry",
                    "observed_at": "2026-01-01T00:00:00Z",
                },
                {
                    "id": 3,
                    "server_id": 30,
                    "read_date": "2026-01-01",
                    "tool_name": "fetch",
                    "title": "Fetch",
                    "description": "Fetch tool",
                    "param_names": json.dumps({"url": 1}),
                    "annotations": json.dumps({}),
                    "tool_sha256": "unique-sha-1",
                    "source": "catalog",
                    "observed_at": "2026-01-01T00:00:00Z",
                },
                {
                    "id": 4,
                    "server_id": 40,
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

    def override_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_session

    response = TestClient(that_app).get("/api/tools/schema-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["tools_observed"] == 4
    assert payload["duplicate_tool_sha256"] == 1
    assert payload["empty_param_tools"] == 1
    assert any(
        item["tool_name"] == "search" and item["max_param_count"] == 3
        for item in payload["top_tools"]
    )
    print("PASS")