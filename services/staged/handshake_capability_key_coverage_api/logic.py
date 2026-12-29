"""Logic for capability-key coverage over the real handshake readings."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import cast, distinct, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpHandshakeReading


KNOWN_CAPABILITY_KEYS = {
    "tools",
    "resources",
    "prompts",
    "logging",
    "completions",
    "experimental",
}


def _normalise_capabilities(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    return {}


def _empty_capability_servers(
    server_ids: Iterable[str], capabilities: Iterable[Any]
) -> int:
    empty_servers = {
        server_id
        for server_id, value in zip(server_ids, capabilities)
        if value is None or not _normalise_capabilities(value)
    }
    return len(empty_servers)


def _python_coverage(db: Session) -> Dict[str, Any]:
    rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.capabilities,
        )
    ).all()

    key_rows: Dict[str, int] = defaultdict(int)
    key_servers: Dict[str, set[str]] = defaultdict(set)

    for server_id, capabilities in rows:
        for key in _normalise_capabilities(capabilities):
            key_rows[key] += 1
            key_servers[key].add(server_id)

    coverage = [
        {
            "key": key,
            "rows": int(key_rows[key]),
            "servers": len(key_servers[key]),
        }
        for key in sorted(
            key_rows,
            key=lambda item: (
                item not in KNOWN_CAPABILITY_KEYS,
                item,
            ),
        )
    ]

    unknown_key_count = sum(
        count for key, count in key_rows.items() if key not in KNOWN_CAPABILITY_KEYS
    )

    return {
        "total_rows": len(rows),
        "coverage": coverage,
        "unknown_key_count": int(unknown_key_count),
        "servers_with_empty_capabilities": _empty_capability_servers(
            (row[0] for row in rows),
            (row[1] for row in rows),
        ),
    }


def _postgres_coverage(db: Session) -> Dict[str, Any]:
    capabilities_jsonb = cast(McpHandshakeReading.capabilities, JSONB)

    total_rows, empty_servers = db.execute(
        select(
            func.count(),
            func.count(
                distinct(McpHandshakeReading.server_id)
            ),
        ).where(
            or_(
                McpHandshakeReading.capabilities.is_(None),
                capabilities_jsonb == cast(literal("{}"), JSONB),
            )
        )
    ).one()

    key_rows = (
        select(
            func.jsonb_object_keys(capabilities_jsonb).label("capability_key"),
            McpHandshakeReading.server_id.label("server_id"),
        )
        .where(McpHandshakeReading.capabilities.is_not(None))
        .subquery()
    )

    grouped = db.execute(
        select(
            key_rows.c.capability_key,
            func.count(),
            func.count(distinct(key_rows.c.server_id)),
        ).group_by(key_rows.c.capability_key)
    ).all()

    coverage: List[Dict[str, Any]] = []
    unknown_key_count = 0

    for key, rows, servers in grouped:
        if key not in KNOWN_CAPABILITY_KEYS:
            unknown_key_count += int(rows)
        coverage.append(
            {
                "key": key,
                "rows": int(rows),
                "servers": int(servers),
            }
        )

    coverage.sort(
        key=lambda item: (
            item["key"] not in KNOWN_CAPABILITY_KEYS,
            item["key"],
        )
    )

    total = db.execute(
        select(func.count()).select_from(McpHandshakeReading)
    ).scalar_one()

    return {
        "total_rows": int(total),
        "coverage": coverage,
        "unknown_key_count": int(unknown_key_count),
        "servers_with_empty_capabilities": int(empty_servers),
    }


def capability_key_coverage(db: Session) -> Dict[str, Any]:
    """Return handshake capability-key row and distinct-server coverage."""
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        return _postgres_coverage(db)
    return _python_coverage(db)


get_capability_key_coverage = capability_key_coverage
compute_capability_key_coverage = capability_key_coverage


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(engine, checkfirst=True)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as db:
        db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-a",
                    read_date=date.today(),
                    capabilities={"tools": {}, "resources": {}},
                ),
                McpHandshakeReading(
                    server_id="server-b",
                    read_date=date.today(),
                    capabilities={"tools": {}},
                ),
                McpHandshakeReading(
                    server_id="server-c",
                    read_date=date.today(),
                    capabilities=None,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    def override_get_session():
        with session_factory() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/handshake/capability-key-coverage")
    def capability_key_coverage_endpoint(
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return capability_key_coverage(db)

    response = TestClient(test_app).get(
        "/api/handshake/capability-key-coverage"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_rows"] == 3
    assert next(
        item for item in payload["coverage"] if item["key"] == "tools"
    )["rows"] == 2
    assert payload["unknown_key_count"] == 0
    print("PASS")


if __name__ == "__main__":
    _self_test()