from __future__ import annotations

from typing import Any, Dict, Iterable, List

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import Column, Integer, MetaData, String, Table, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


_metadata = MetaData()

McpHandshakeReading = Table(
    "mcp_handshake_readings",
    _metadata,
    Column("id", Integer, primary_key=True),
    Column("server_id", String),
    Column("protocol_version", String),
    Column("init_status", Integer),
    Column("tool_count", Integer),
    Column("source", String),
)

router = APIRouter(prefix="/api")


def _protocol_version(value: Any) -> str:
    return "unknown" if value is None else str(value)


def _source_name(value: Any) -> str:
    return "unknown" if value is None else str(value)


def _median(values: Iterable[int]) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return (ordered[middle - 1] + ordered[middle]) / 2.0


@router.get("/handshake/protocol-versions")
def handshake_protocol_versions(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    rows = db.execute(
        select(
            McpHandshakeReading.c.server_id,
            McpHandshakeReading.c.protocol_version,
            McpHandshakeReading.c.init_status,
            McpHandshakeReading.c.tool_count,
            McpHandshakeReading.c.source,
        )
    ).all()

    protocol_counts: Dict[str, int] = {}
    protocol_servers: Dict[str, set[str]] = {}
    init_status = {"ok": 0, "error": 0, "unknown": 0}
    source_counts: Dict[str, int] = {}
    server_ids: set[str] = set()
    tool_counts: List[int] = []

    for row in rows:
        server_id = row.server_id
        if server_id is not None:
            server_ids.add(str(server_id))

        version = _protocol_version(row.protocol_version)
        protocol_counts[version] = protocol_counts.get(version, 0) + 1
        protocol_servers.setdefault(version, set())
        if server_id is not None:
            protocol_servers[version].add(str(server_id))

        if row.init_status is None:
            init_status["unknown"] += 1
        elif row.init_status == 200:
            init_status["ok"] += 1
        elif row.init_status >= 400:
            init_status["error"] += 1

        if row.tool_count is not None:
            tool_counts.append(int(row.tool_count))

        source = _source_name(row.source)
        source_counts[source] = source_counts.get(source, 0) + 1

    by_protocol_version = [
        {
            "protocol_version": version,
            "count": protocol_counts[version],
            "servers": len(protocol_servers[version]),
        }
        for version in sorted(protocol_counts)
    ]

    sources = [
        {"source": source, "count": count}
        for source, count in sorted(source_counts.items())
    ]

    return {
        "total_readings": len(rows),
        "server_count": len(server_ids),
        "by_protocol_version": by_protocol_version,
        "init_status": init_status,
        "tool_count": {
            "min": min(tool_counts) if tool_counts else 0,
            "median": _median(tool_counts),
            "max": max(tool_counts) if tool_counts else 0,
        },
        "sources": sources,
    }


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    _metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with testing_session() as db:
        db.execute(
            McpHandshakeReading.insert().values(
                id=1,
                server_id="server-1",
                protocol_version="2024-11-05",
                init_status=200,
                tool_count=0,
                source="seed",
            )
        )
        db.execute(
            McpHandshakeReading.insert().values(
                id=2,
                server_id="server-2",
                protocol_version="2024-11-05",
                init_status=400,
                tool_count=3,
                source="seed",
            )
        )
        db.execute(
            McpHandshakeReading.insert().values(
                id=3,
                server_id="server-3",
                protocol_version=None,
                init_status=None,
                tool_count=12,
                source="seed",
            )
        )
        db.commit()

    def override_get_session():
        with testing_session() as db:
            yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/handshake/protocol-versions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_readings"] == 3
    assert len(payload["by_protocol_version"]) == 2
    assert payload["init_status"]["ok"] == 1
    assert payload["init_status"]["error"] == 1
    print("PASS")