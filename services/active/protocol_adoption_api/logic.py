"""Data and computation layer for protocol adoption reporting."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, Iterable, Set

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot


def _date_key(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()[:10]
    return str(value)[:10]


def _capability_names(value: Any) -> Set[str]:
    if value is None:
        return set()
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return set()
        try:
            decoded = json.loads(text)
        except (TypeError, ValueError):
            return {part.strip() for part in text.split(",") if part.strip()}
        return _capability_names(decoded)

    if isinstance(value, dict):
        if not value:
            return set()
        names: Set[str] = set()
        for key, nested in value.items():
            names.add(str(key))
            if isinstance(nested, dict):
                names.update(str(name) for name in nested)
        return names

    if isinstance(value, (list, tuple, set)):
        names: Set[str] = set()
        for item in value:
            if isinstance(item, dict):
                if "name" in item:
                    names.add(str(item["name"]))
                else:
                    names.update(str(key) for key in item)
            elif item is not None and str(item).strip():
                names.add(str(item).strip())
        return names

    text = str(value).strip()
    return {text} if text else set()


def protocol_version_counts(db: Session) -> Dict[str, Dict[str, int]]:
    """Count servers by protocol version and reading date."""
    rows = db.execute(
        select(
            McpHandshakeReading.read_date,
            McpHandshakeReading.protocol_version,
            func.count(McpHandshakeReading.id),
        )
        .group_by(
            McpHandshakeReading.read_date,
            McpHandshakeReading.protocol_version,
        )
    ).all()

    counts: Dict[str, Dict[str, int]] = {}
    for read_date, version, count in rows:
        key = str(version).strip() if version is not None and str(version).strip() else "unknown"
        counts.setdefault(_date_key(read_date), {})[key] = int(count)
    return counts


def capability_counts(db: Session) -> Dict[str, Dict[str, int]]:
    """Count servers advertising each MCP capability by reading date."""
    rows = db.execute(
        select(
            McpHandshakeReading.read_date,
            McpHandshakeReading.server_id,
            McpHandshakeReading.capabilities,
        )
    ).all()

    counts: Dict[str, Dict[str, int]] = {}
    for read_date, _server_id, capabilities in rows:
        names = _capability_names(capabilities)
        if not names:
            names = {"unknown"}
        bucket = counts.setdefault(_date_key(read_date), {})
        for name in names:
            bucket[name] = bucket.get(name, 0) + 1
    return counts


def tool_adoption_counts(db: Session) -> Dict[str, Dict[str, Any]]:
    """Count handshake tool totals and anonymous tool-list observations by date."""
    handshake_rows = db.execute(
        select(
            McpHandshakeReading.read_date,
            McpHandshakeReading.server_id,
            McpHandshakeReading.tool_count,
        )
    ).all()
    snapshot_rows = db.execute(
        select(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
        )
    ).all()

    snapshots: Dict[tuple[str, str], Set[str]] = {}
    tool_names: Dict[str, Dict[str, int]] = {}
    for read_date, server_id, tool_name in snapshot_rows:
        date_key = _date_key(read_date)
        server_key = str(server_id)
        snapshots.setdefault((date_key, server_key), set()).add(str(tool_name))
        name_bucket = tool_names.setdefault(date_key, {})
        name_bucket[str(tool_name)] = name_bucket.get(str(tool_name), 0) + 1

    result: Dict[str, Dict[str, Any]] = {}
    for read_date, server_id, tool_count in handshake_rows:
        date_key = _date_key(read_date)
        server_key = str(server_id)
        bucket = result.setdefault(
            date_key,
            {
                "handshake_tool_counts": {},
                "tool_list_availability": {},
                "tool_list_sizes": {},
                "tool_names": {},
            },
        )

        count_key = "unknown" if tool_count is None else str(int(tool_count))
        handshake_counts = bucket["handshake_tool_counts"]
        handshake_counts[count_key] = handshake_counts.get(count_key, 0) + 1

        has_list = (date_key, server_key) in snapshots
        availability = bucket["tool_list_availability"]
        availability_key = "known" if has_list else "unknown"
        availability[availability_key] = availability.get(availability_key, 0) + 1

        if has_list:
            size = len(snapshots[(date_key, server_key)])
            sizes = bucket["tool_list_sizes"]
            sizes[str(size)] = sizes.get(str(size), 0) + 1

    for date_key, names in tool_names.items():
        bucket = result.setdefault(
            date_key,
            {
                "handshake_tool_counts": {},
                "tool_list_availability": {},
                "tool_list_sizes": {},
                "tool_names": {},
            },
        )
        bucket["tool_names"] = names
    return result


def protocol_adoption_by_date(db: Session) -> Dict[str, Dict[str, Any]]:
    """Return protocol, capability, and tool-adoption counts by date."""
    versions = protocol_version_counts(db)
    capabilities = capability_counts(db)
    tools = tool_adoption_counts(db)

    dates = set(versions) | set(capabilities) | set(tools)
    result: Dict[str, Dict[str, Any]] = {}
    for date_key in sorted(dates):
        row: Dict[str, Any] = {
            "protocol_versions": versions.get(date_key, {}),
            "capabilities": capabilities.get(date_key, {}),
        }
        if date_key in tools:
            row["tool_adoption"] = tools[date_key]
        result[date_key] = row
    return result


def protocol_adoption_summary(db: Session) -> Dict[str, Dict[str, Any]]:
    """Alias for the complete protocol-adoption summary."""
    return protocol_adoption_by_date(db)


def adoption_by_date(db: Session) -> Dict[str, Dict[str, Any]]:
    """Alias for the complete protocol-adoption summary."""
    return protocol_adoption_by_date(db)


def get_protocol_adoption(db: Session) -> Dict[str, Dict[str, Any]]:
    """Return the complete protocol-adoption summary."""
    return protocol_adoption_by_date(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpHandshakeReading.__table__.create(test_engine)
    McpToolListSnapshot.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    with test_session_factory() as session:
        session.add_all(
            [
                McpHandshakeReading(
                    id=1,
                    server_id="alpha",
                    read_date=date(2026, 12, 17),
                    init_status="ok",
                    tools_status="ok",
                    protocol_version="2025-06-18",
                    capabilities='{"tools": {}, "prompts": {}}',
                    tool_count=None,
                ),
                McpHandshakeReading(
                    id=2,
                    server_id="beta",
                    read_date=date(2026, 12, 17),
                    init_status="ok",
                    tools_status="unknown",
                    protocol_version=None,
                    capabilities=None,
                    tool_count=None,
                ),
                McpHandshakeReading(
                    id=3,
                    server_id="gamma",
                    read_date=date(2026, 12, 17),
                    init_status="ok",
                    tools_status="ok",
                    protocol_version="2025-11-25",
                    capabilities='{"tools": {}}',
                    tool_count=0,
                ),
                McpToolListSnapshot(
                    id=1,
                    server_id="alpha",
                    read_date=date(2026, 12, 17),
                    tool_name="search",
                ),
            ]
        )
        session.commit()

        summary = protocol_adoption_by_date(session)
        row = summary["2026-12-17"]
        assert row["protocol_versions"] == {
            "2025-06-18": 1,
            "unknown": 1,
            "2025-11-25": 1,
        }
        assert row["capabilities"] == {"tools": 2, "prompts": 1, "unknown": 1}
        assert row["tool_adoption"]["handshake_tool_counts"] == {"unknown": 2, "0": 1}
        assert row["tool_adoption"]["tool_list_availability"] == {"known": 1, "unknown": 2}
        assert row["tool_adoption"]["tool_list_sizes"] == {"1": 1}
        assert row["tool_adoption"]["tool_names"] == {"search": 1}

    that_app = FastAPI()

    def override_get_session():
        with test_session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/protocol-adoption")
    def protocol_adoption(session: Session = Depends(get_session)):
        return protocol_adoption_by_date(session)

    assert that_app.dependency_overrides[get_session] is override_get_session
    print("PASS")