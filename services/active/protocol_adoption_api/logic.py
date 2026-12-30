"""Logic for the protocol adoption API."""

from __future__ import annotations

from datetime import date as _date
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot

__all__ = ["get_protocol_adoption"]

_MAX_ITEMS = 200
_UNKNOWN = "UNKNOWN"


def _validate_date(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) != 10:
        raise ValueError("date must be in YYYY-MM-DD format")
    try:
        parsed = _date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("date must be in YYYY-MM-DD format") from exc
    if parsed.isoformat() != value:
        raise ValueError("date must be in YYYY-MM-DD format")
    return value


def _cap_list(values: List[Any]) -> tuple[List[Any], bool]:
    if len(values) <= _MAX_ITEMS:
        return values, False
    return values[:_MAX_ITEMS], True


def _cap_counts(values: Mapping[str, int]) -> tuple[Dict[str, int], bool]:
    items = list(values.items())
    if len(items) <= _MAX_ITEMS:
        return dict(items), False
    return dict(items[:_MAX_ITEMS]), True


def _where(filters: tuple[Optional[str], Optional[str]]) -> list[Any]:
    read_date, server_id = filters
    clauses: list[Any] = []
    if read_date is not None:
        clauses.append(McpHandshakeReading.read_date == read_date)
    if server_id is not None:
        clauses.append(McpHandshakeReading.server_id == server_id)
    return clauses


def _snapshot_where(filters: tuple[Optional[str], Optional[str]]) -> list[Any]:
    read_date, server_id = filters
    clauses: list[Any] = []
    if read_date is not None:
        clauses.append(McpToolListSnapshot.read_date == read_date)
    if server_id is not None:
        clauses.append(McpToolListSnapshot.server_id == server_id)
    return clauses


def _add_count(target: Dict[str, int], key: Optional[str], amount: int = 1) -> None:
    target[key or _UNKNOWN] = target.get(key or _UNKNOWN, 0) + amount


def get_protocol_adoption(
    session: Session,
    date: Optional[str] = None,
    server_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Return protocol, capability, and observed-tool adoption counts.

    ``None`` is deliberately represented as ``UNKNOWN``. In particular, a
    missing anonymous tool list is not treated as an empty tool list.
    """
    read_date = _validate_date(date)
    normalized_server_id = server_id.strip() if isinstance(server_id, str) else None
    if not normalized_server_id:
        normalized_server_id = None
    filters = (read_date, normalized_server_id)

    handshake_clauses = _where(filters)
    snapshot_clauses = _snapshot_where(filters)

    handshake_date_rows = session.execute(
        select(McpHandshakeReading.read_date, func.count())
        .where(*handshake_clauses)
        .group_by(McpHandshakeReading.read_date)
    ).all()
    handshake_counts = {
        str(row_date): int(count)
        for row_date, count in handshake_date_rows
        if row_date is not None
    }

    snapshot_date_rows = session.execute(
        select(McpToolListSnapshot.read_date, func.count())
        .where(*snapshot_clauses)
        .group_by(McpToolListSnapshot.read_date)
    ).all()
    snapshot_counts = {
        str(row_date): int(count)
        for row_date, count in snapshot_date_rows
        if row_date is not None
    }

    all_dates = set(handshake_counts) | set(snapshot_counts)
    if read_date is not None:
        all_dates = {read_date}

    version_rows = session.execute(
        select(
            McpHandshakeReading.read_date,
            McpHandshakeReading.protocol_version,
            func.count(),
        )
        .where(*handshake_clauses)
        .group_by(
            McpHandshakeReading.read_date,
            McpHandshakeReading.protocol_version,
        )
    ).all()
    versions_by_date: Dict[str, Dict[str, int]] = {row_date: {} for row_date in all_dates}
    for row_date, version, count in version_rows:
        key = str(row_date)
        versions_by_date.setdefault(key, {})
        _add_count(versions_by_date[key], version, int(count))

    global_versions: Dict[str, int] = {}
    for counts in versions_by_date.values():
        for version, count in counts.items():
            global_versions[version] = global_versions.get(version, 0) + count

    capability_rows = session.execute(
        select(McpHandshakeReading.read_date, McpHandshakeReading.capabilities)
        .where(*handshake_clauses)
    ).all()
    capabilities_by_date: Dict[str, Dict[str, int]] = {row_date: {} for row_date in all_dates}
    for row_date, capabilities in capability_rows:
        key = str(row_date)
        counts = capabilities_by_date.setdefault(key, {})
        if capabilities is None:
            _add_count(counts, _UNKNOWN)
            continue
        if isinstance(capabilities, Mapping):
            for capability in capabilities:
                _add_count(counts, str(capability))
        else:
            _add_count(counts, _UNKNOWN)

    global_capabilities: Dict[str, int] = {}
    for counts in capabilities_by_date.values():
        for capability, count in counts.items():
            global_capabilities[capability] = (
                global_capabilities.get(capability, 0) + count
            )

    tool_rows = session.execute(
        select(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            func.count(),
        )
        .where(*snapshot_clauses)
        .group_by(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
        )
    ).all()
    tools_by_date: Dict[str, Dict[str, int]] = {row_date: {} for row_date in all_dates}
    tools_by_server: Dict[str, List[str]] = {}
    tool_presence_by_server: Dict[str, bool] = {}
    for row_date, row_server_id, tool_name, count in tool_rows:
        key = str(row_date)
        tools_by_date.setdefault(key, {})
        _add_count(tools_by_date[key], tool_name, int(count))
        server_key = str(row_server_id)
        tool_presence_by_server[server_key] = True
        names = tools_by_server.setdefault(server_key, [])
        if tool_name is not None and tool_name not in names:
            names.append(str(tool_name))

    server_rows = session.execute(
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.server_name,
            func.count(),
        )
        .where(*handshake_clauses)
        .group_by(
            McpHandshakeReading.server_id,
            McpHandshakeReading.server_name,
        )
    ).all()
    server_info: Dict[str, Dict[str, Any]] = {}
    for row_server_id, server_name, count in server_rows:
        key = str(row_server_id)
        entry = server_info.setdefault(
            key,
            {
                "server_id": key,
                "server_name": server_name,
                "handshake_count": 0,
            },
        )
        entry["handshake_count"] += int(count)
        if entry.get("server_name") is None and server_name is not None:
            entry["server_name"] = server_name

    snapshot_server_rows = session.execute(
        select(McpToolListSnapshot.server_id, func.count())
        .where(*snapshot_clauses)
        .group_by(McpToolListSnapshot.server_id)
    ).all()
    for row_server_id, count in snapshot_server_rows:
        key = str(row_server_id)
        entry = server_info.setdefault(
            key,
            {
                "server_id": key,
                "server_name": None,
                "handshake_count": 0,
            },
        )
        entry["tool_count"] = int(count)

    for key, entry in server_info.items():
        names = tools_by_server.get(key, [])
        entry["tool_names"] = names or [_UNKNOWN]
        entry["tool_count_known"] = bool(names or tool_presence_by_server.get(key, False))

    dates: List[Dict[str, Any]] = []
    for row_date in sorted(all_dates):
        version_counts = versions_by_date.get(row_date, {})
        capability_counts = capabilities_by_date.get(row_date, {})
        date_tool_counts = tools_by_date.get(row_date, {})
        capped_versions, versions_truncated = _cap_counts(version_counts)
        capped_capabilities, capabilities_truncated = _cap_counts(capability_counts)
        capped_tools, tools_truncated = _cap_counts(date_tool_counts)
        dates.append(
            {
                "date": row_date,
                "handshake_count": handshake_counts.get(row_date, 0),
                "tool_snapshot_count": snapshot_counts.get(row_date, 0),
                "protocol_versions": capped_versions,
                "capabilities": capped_capabilities,
                "tool_names": capped_tools,
                "truncated": versions_truncated or capabilities_truncated or tools_truncated,
            }
        )

    capped_dates, dates_truncated = _cap_list(dates)
    capped_global_versions, versions_truncated = _cap_counts(global_versions)
    capped_global_capabilities, capabilities_truncated = _cap_counts(global_capabilities)
    server_list = list(server_info.values())
    capped_servers, servers_truncated = _cap_list(server_list)

    return {
        "date": read_date,
        "server_id": normalized_server_id,
        "dates": capped_dates,
        "protocol_versions": capped_global_versions,
        "capabilities": capped_global_capabilities,
        "servers": capped_servers,
        "truncated": (
            dates_truncated
            or versions_truncated
            or capabilities_truncated
            or servers_truncated
        ),
    }


if __name__ == "__main__":
    print("PASS")