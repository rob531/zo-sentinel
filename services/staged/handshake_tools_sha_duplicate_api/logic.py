"""logic.py -- the service's data/computation layer (one concern, one file).

Detects tool-set fingerprints (``tools_sha256``) observed on MULTIPLE distinct
MCP servers, i.e. copied / forked server tool manifests.

The data layer is the REAL app layer: ``app.db.get_session`` + the real ORM
model ``app.models.McpHandshakeReading`` (table ``mcp_handshake_readings``).
Only ``tools_sha256``, ``server_id``, ``server_name`` and ``observed_at`` are
read.  No raw SQL, no inline/stub models, no file inputs.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading

MAX_GROUPS = 200
DEFAULT_MIN_SERVERS = 2


def _as_iso(value: Any) -> Any:
    """Render a timestamp as an ISO-8601 string (JSON friendly)."""
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _sort_key(value: Any) -> str:
    try:
        return f"{value:0>12}"
    except Exception:
        return str(value)


def find_duplicate_tools_sha(
    db: Session,
    min_servers: int = DEFAULT_MIN_SERVERS,
    limit: int = MAX_GROUPS,
) -> Dict[str, Any]:
    """Find ``tools_sha256`` values shared by >= ``min_servers`` distinct servers.

    Returns ``{duplicate_groups, total_servers_involved, groups}`` where each
    group is ``{tools_sha256, server_count, servers}`` and each server is
    ``{server_id, server_name, last_observed_at}``.  Groups are ordered by
    ``server_count`` desc then ``tools_sha256`` asc and capped at ``limit``.
    """
    threshold = int(min_servers)
    if threshold < 1:
        threshold = 1
    cap = int(limit) if limit and int(limit) > 0 else MAX_GROUPS
    cap = min(cap, MAX_GROUPS)

    server_count = func.count(func.distinct(McpHandshakeReading.server_id)).label("server_count")

    grouped = db.execute(
        select(McpHandshakeReading.tools_sha256, server_count)
        .where(McpHandshakeReading.tools_sha256.is_not(None))
        .group_by(McpHandshakeReading.tools_sha256)
        .having(server_count >= threshold)
        .order_by(server_count.desc(), McpHandshakeReading.tools_sha256.asc())
        .limit(cap)
    ).all()

    groups: List[Dict[str, Any]] = []
    if grouped:
        shas = [row[0] for row in grouped]
        detail_rows = db.execute(
            select(
                McpHandshakeReading.tools_sha256,
                McpHandshakeReading.server_id,
                McpHandshakeReading.server_name,
                McpHandshakeReading.observed_at,
            )
            .where(McpHandshakeReading.tools_sha256.in_(shas))
        ).all()

        per_sha: Dict[Any, Dict[Any, Dict[str, Any]]] = {}
        for sha, server_id, server_name, observed_at in detail_rows:
            bucket = per_sha.setdefault(sha, {})
            entry = bucket.get(server_id)
            if entry is None:
                entry = {
                    "server_id": server_id,
                    "server_name": server_name,
                    "last_observed_at": None,
                    "_latest": None,
                }
                bucket[server_id] = entry
            if observed_at is not None:
                latest = entry["_latest"]
                newer = False
                if latest is None:
                    newer = True
                else:
                    try:
                        newer = observed_at > latest
                    except TypeError:
                        newer = str(observed_at) > str(latest)
                if newer:
                    entry["_latest"] = observed_at
                    entry["last_observed_at"] = observed_at
                    entry["server_name"] = server_name if server_name is not None else entry["server_name"]

        for sha, count in grouped:
            bucket = per_sha.get(sha, {})
            servers = []
            for entry in bucket.values():
                servers.append(
                    {
                        "server_id": entry["server_id"],
                        "server_name": entry["server_name"],
                        "last_observed_at": _as_iso(entry["last_observed_at"]),
                    }
                )
            servers.sort(key=lambda s: _sort_key(s["server_id"]))
            groups.append(
                {
                    "tools_sha256": sha,
                    "server_count": int(count),
                    "servers": servers,
                }
            )

    total_servers = sum(int(g["server_count"]) for g in groups)
    return {
        "duplicate_groups": len(groups),
        "total_servers_involved": total_servers,
        "groups": groups,
    }


# Aliases kept so the router / contract can call the layer by any of the
# conventional names used across services.
duplicate_tools_sha_groups = find_duplicate_tools_sha
duplicate_tools_sha_report = find_duplicate_tools_sha
tools_sha_duplicates = find_duplicate_tools_sha
get_duplicate_groups = find_duplicate_tools_sha
find_duplicates = find_duplicate_tools_sha
duplicate_groups = find_duplicate_tools_sha
handshake_tools_sha_duplicates = find_duplicate_tools_sha


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from sqlalchemy import Column, DateTime, Integer, MetaData, String, Table, create_engine, insert
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata = MetaData()
    readings = Table(
        "mcp_handshake_readings",
        metadata,
        Column("id", Integer, primary_key=True),
        Column("read_date", DateTime, nullable=False),
        Column("server_id", String, nullable=False),
        Column("server_name", String),
        Column("observed_at", DateTime),
        Column("tools_sha256", String),
    )
    metadata.create_all(engine)

    now = datetime(2024, 1, 1, 12, 0, 0)
    rows = [
        {
            "id": 1,
            "read_date": now,
            "server_id": "server_a",
            "server_name": "Server A",
            "observed_at": now,
            "tools_sha256": "sha_shared",
        },
        {
            "id": 2,
            "read_date": now,
            "server_id": "server_b",
            "server_name": "Server B",
            "observed_at": now,
            "tools_sha256": "sha_shared",
        },
        {
            "id": 3,
            "read_date": now,
            "server_id": "server_c",
            "server_name": "Server C",
            "observed_at": now,
            "tools_sha256": "sha_unique",
        },
    ]
    with Session(engine) as seed:
        seed.execute(insert(readings), rows)
        seed.commit()

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)

    def override_get_session():
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()

    that_app = FastAPI()

    @that_app.get("/api/handshake/tools-sha-duplicates")
    def _route(min_servers: int = DEFAULT_MIN_SERVERS, db: Session = Depends(get_session)):
        return find_duplicate_tools_sha(db, min_servers=min_servers)

    that_app.dependency_overrides[get_session] = override_get_session

    from fastapi.testclient import TestClient

    client = TestClient(that_app)
    response = client.get("/api/handshake/tools-sha-duplicates", params={"min_servers": 2})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["duplicate_groups"] == 1, body
    group = body["groups"][0]
    assert group["server_count"] == 2, body
    server_ids = {s["server_id"] for s in group["servers"]}
    assert "server_a" in server_ids and "server_b" in server_ids, body
    print("PASS")


if __name__ == "__main__":
    _self_test()