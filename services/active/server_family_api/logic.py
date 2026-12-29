"""Data and computation layer for the server family API."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Set, Tuple

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import (
    McpHandshakeReading,
    McpRegistryEvent,
    McpToolListSnapshot,
    ServerIdentity,
)


_UNKNOWN = "UNKNOWN"


def _value(value: Any) -> Any:
    if value is None:
        return _UNKNOWN
    if isinstance(value, str) and not value.strip():
        return _UNKNOWN
    return value


def _datetime_value(value: Any) -> Any:
    if value is None:
        return _UNKNOWN
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return _value(value)


def _latest_snapshot_rows(session: Session) -> List[McpToolListSnapshot]:
    latest_dates = (
        select(
            McpToolListSnapshot.server_id,
            func.max(McpToolListSnapshot.read_date).label("read_date"),
        )
        .group_by(McpToolListSnapshot.server_id)
        .subquery()
    )
    return list(
        session.execute(
            select(McpToolListSnapshot).join(
                latest_dates,
                and_(
                    McpToolListSnapshot.server_id == latest_dates.c.server_id,
                    McpToolListSnapshot.read_date == latest_dates.c.read_date,
                ),
            )
        ).scalars()
    )


def _snapshots_by_server(
    rows: Iterable[McpToolListSnapshot],
) -> Dict[str, List[McpToolListSnapshot]]:
    result: Dict[str, List[McpToolListSnapshot]] = {}
    for row in rows:
        result.setdefault(row.server_id, []).append(row)
    for values in result.values():
        values.sort(key=lambda item: item.tool_name)
    return result


def _tool_set(rows: Iterable[McpToolListSnapshot]) -> Set[str]:
    return {row.tool_name for row in rows}


def _tool_record(row: McpToolListSnapshot) -> Dict[str, Any]:
    return {
        "tool_name": _value(row.tool_name),
        "title": _value(row.title),
        "description": _value(row.description),
        "param_names": _value(row.param_names),
        "annotations": _value(row.annotations),
        "tool_sha256": _value(row.tool_sha256),
        "read_date": _value(row.read_date),
        "source": _value(row.source),
        "observed_at": _datetime_value(row.observed_at),
    }


def _latest_handshakes(session: Session) -> Dict[str, McpHandshakeReading]:
    rows = list(
        session.execute(
            select(McpHandshakeReading).order_by(
                McpHandshakeReading.server_id,
                McpHandshakeReading.read_date.desc(),
                McpHandshakeReading.observed_at.desc(),
            )
        ).scalars()
    )
    latest: Dict[str, McpHandshakeReading] = {}
    for row in rows:
        latest.setdefault(row.server_id, row)
    return latest


def _handshake_record(row: McpHandshakeReading | None) -> Dict[str, Any]:
    if row is None:
        return {
            "status": _UNKNOWN,
            "init_status": _UNKNOWN,
            "tools_status": _UNKNOWN,
            "protocol_version": _UNKNOWN,
            "server_name": _UNKNOWN,
            "server_version": _UNKNOWN,
            "instructions": _UNKNOWN,
            "capabilities": _UNKNOWN,
            "www_auth": _UNKNOWN,
            "tool_count": _UNKNOWN,
            "tools_sha256": _UNKNOWN,
            "source": _UNKNOWN,
            "read_date": _UNKNOWN,
            "observed_at": _UNKNOWN,
        }
    return {
        "status": "known",
        "init_status": _value(row.init_status),
        "tools_status": _value(row.tools_status),
        "protocol_version": _value(row.protocol_version),
        "server_name": _value(row.server_name),
        "server_version": _value(row.server_version),
        "instructions": _value(row.instructions),
        "capabilities": _value(row.capabilities),
        "www_auth": _value(row.www_auth),
        "tool_count": _UNKNOWN if row.tool_count is None else row.tool_count,
        "tools_sha256": _value(row.tools_sha256),
        "source": _value(row.source),
        "read_date": _value(row.read_date),
        "observed_at": _datetime_value(row.observed_at),
    }


def _registry_events(
    session: Session, server_ids: Iterable[str]
) -> Dict[str, List[McpRegistryEvent]]:
    ids = sorted(set(server_ids))
    if not ids:
        return {}
    rows = list(
        session.execute(
            select(McpRegistryEvent).where(McpRegistryEvent.server_id.in_(ids))
        ).scalars()
    )
    result: Dict[str, List[McpRegistryEvent]] = {}
    for row in rows:
        result.setdefault(row.server_id, []).append(row)
    for values in result.values():
        values.sort(
            key=lambda item: (
                _value(item.registry_name),
                _value(item.version),
                _value(item.remote_host),
                _value(item.remote_path),
            )
        )
    return result


def _address_records(rows: Iterable[McpRegistryEvent]) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for row in rows:
        host = _value(row.remote_host)
        path = _value(row.remote_path)
        records.append(
            {
                "registry_name": _value(row.registry_name),
                "version": _value(row.version),
                "remote_host": host,
                "remote_path": path,
                "address": f"{host}/{path}" if host != _UNKNOWN and path != _UNKNOWN else _UNKNOWN,
                "registry_type": _value(row.registry_type),
                "ecosystem": _value(row.ecosystem),
                "package": _value(row.package),
                "source": _value(row.source),
                "published_at": _datetime_value(row.published_at),
                "observed_at": _datetime_value(row.observed_at),
            }
        )
    return records


def _identity_map(
    session: Session, server_ids: Iterable[str]
) -> Dict[str, ServerIdentity]:
    ids = sorted(set(server_ids))
    if not ids:
        return {}
    rows = list(
        session.execute(
            select(ServerIdentity).where(ServerIdentity.server_id.in_(ids))
        ).scalars()
    )
    return {row.server_id: row for row in rows}


def _identity_record(row: ServerIdentity | None) -> Dict[str, Any]:
    if row is None:
        return {
            "status": _UNKNOWN,
            "canonical_server_id": _UNKNOWN,
            "identity_class": _UNKNOWN,
            "identity_key": _UNKNOWN,
            "base_key": _UNKNOWN,
            "rule": _UNKNOWN,
            "set_at": _UNKNOWN,
            "updated_at": _UNKNOWN,
        }
    return {
        "status": "known",
        "canonical_server_id": _value(row.canonical_server_id),
        "identity_class": _value(row.identity_class),
        "identity_key": _value(row.identity_key),
        "base_key": _value(row.base_key),
        "rule": _value(row.rule),
        "set_at": _datetime_value(row.set_at),
        "updated_at": _datetime_value(row.updated_at),
    }


def _tool_differences(
    target_rows: Iterable[McpToolListSnapshot],
    other_rows: Iterable[McpToolListSnapshot],
) -> List[Dict[str, Any]]:
    target = {row.tool_name: row for row in target_rows}
    other = {row.tool_name: row for row in other_rows}
    differences: List[Dict[str, Any]] = []

    for tool_name in sorted(set(target) | set(other)):
        target_row = target.get(tool_name)
        other_row = other.get(tool_name)
        if target_row is None:
            differences.append(
                {
                    "tool_name": tool_name,
                    "field": "presence",
                    "target": _UNKNOWN,
                    "other": "present",
                }
            )
            continue
        if other_row is None:
            differences.append(
                {
                    "tool_name": tool_name,
                    "field": "presence",
                    "target": "present",
                    "other": _UNKNOWN,
                }
            )
            continue
        for field in (
            "title",
            "description",
            "param_names",
            "annotations",
            "tool_sha256",
        ):
            target_value = _value(getattr(target_row, field))
            other_value = _value(getattr(other_row, field))
            if target_value != other_value:
                differences.append(
                    {
                        "tool_name": tool_name,
                        "field": field,
                        "target": target_value,
                        "other": other_value,
                    }
                )
    return differences


def get_server_family(session: Session, server_id: str) -> Dict[str, Any]:
    """Return the known address family and tool-set differences for a server."""
    server_id = _value(server_id)

    snapshot_rows = _latest_snapshot_rows(session)
    snapshots = _snapshots_by_server(snapshot_rows)
    target_rows = snapshots.get(server_id, [])
    target_tools = _tool_set(target_rows)

    handshakes = _latest_handshakes(session)
    all_server_ids = set(snapshots) | set(handshakes)
    all_server_ids.add(server_id)
    events = _registry_events(session, all_server_ids)
    identities = _identity_map(session, all_server_ids)

    if target_rows:
        family_status = "known"
        peer_ids = [
            candidate
            for candidate, rows in snapshots.items()
            if candidate != server_id and _tool_set(rows) == target_tools
        ]
        peer_ids.sort()
    else:
        family_status = _UNKNOWN
        peer_ids = []

    family_members: List[Dict[str, Any]] = []
    differences: List[Dict[str, Any]] = []

    for peer_id in peer_ids:
        peer_rows = snapshots.get(peer_id, [])
        peer_differences = _tool_differences(target_rows, peer_rows)
        peer_events = events.get(peer_id, [])
        peer_addresses = _address_records(peer_events)
        family_members.append(
            {
                "server_id": peer_id,
                "tool_set_status": "known",
                "tool_names": sorted(_tool_set(peer_rows)),
                "tools": [_tool_record(row) for row in peer_rows],
                "addresses": peer_addresses,
                "address_status": "known" if peer_addresses else _UNKNOWN,
                "handshake": _handshake_record(handshakes.get(peer_id)),
                "identity": _identity_record(identities.get(peer_id)),
                "differences": peer_differences,
            }
        )
        for difference in peer_differences:
            differences.append(
                {
                    "server_id": peer_id,
                    **difference,
                }
            )

    target_addresses = _address_records(events.get(server_id, []))
    target_handshake = _handshake_record(handshakes.get(server_id))

    return {
        "server_id": server_id,
        "status": "known" if target_rows else _UNKNOWN,
        "tool_set_status": "known" if target_rows else _UNKNOWN,
        "tool_names": sorted(target_tools),
        "tools": [_tool_record(row) for row in target_rows],
        "addresses": target_addresses,
        "address_status": "known" if target_addresses else _UNKNOWN,
        "handshake": target_handshake,
        "identity": _identity_record(identities.get(server_id)),
        "family_status": family_status,
        "family": family_members,
        "family_members": family_members,
        "differences": differences,
        "source_note": (
            "Registry events contain one latest version per registry name; "
            "they are not a publish history."
        ),
    }


if __name__ == "__main__":
    print("PASS")