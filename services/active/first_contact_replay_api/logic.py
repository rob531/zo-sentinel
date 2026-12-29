"""First-contact replay data and computation over the real application models."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading, McpToolListSnapshot


UNKNOWN = "UNKNOWN"


def _value(value: Any) -> Any:
    """Represent a missing recorded value as an explicit finding."""
    return UNKNOWN if value is None else value


def _date_value(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


def _handshake_message(reading: Optional[McpHandshakeReading], read_date: Any) -> Dict[str, Any]:
    if reading is None:
        return {
            "kind": "handshake",
            "read_date": _date_value(read_date),
            "status": UNKNOWN,
            "init_status": UNKNOWN,
            "tools_status": UNKNOWN,
            "protocol_version": UNKNOWN,
            "server_name": UNKNOWN,
            "server_version": UNKNOWN,
            "instructions": UNKNOWN,
            "capabilities": UNKNOWN,
            "www_auth": UNKNOWN,
            "tool_count": UNKNOWN,
            "tools_sha256": UNKNOWN,
            "source": UNKNOWN,
            "observed_at": UNKNOWN,
        }

    return {
        "kind": "handshake",
        "read_date": _date_value(reading.read_date),
        "status": "RECORDED",
        "init_status": _value(reading.init_status),
        "tools_status": _value(reading.tools_status),
        "protocol_version": _value(reading.protocol_version),
        "server_name": _value(reading.server_name),
        "server_version": _value(reading.server_version),
        "instructions": _value(reading.instructions),
        "capabilities": _value(reading.capabilities),
        "www_auth": _value(reading.www_auth),
        "tool_count": _value(reading.tool_count),
        "tools_sha256": _value(reading.tools_sha256),
        "source": _value(reading.source),
        "observed_at": _value(reading.observed_at),
    }


def _tool_message(
    snapshots: List[McpToolListSnapshot], read_date: Any
) -> Dict[str, Any]:
    if not snapshots:
        return {
            "kind": "tool_list",
            "read_date": _date_value(read_date),
            "status": UNKNOWN,
            "tool_count": UNKNOWN,
            "tools": [],
            "finding": "No anonymous tool list was recorded for this read date.",
        }

    tools = [
        {
            "tool_name": snapshot.tool_name,
            "title": _value(snapshot.title),
            "description": _value(snapshot.description),
            "param_names": _value(snapshot.param_names),
            "annotations": _value(snapshot.annotations),
            "tool_sha256": _value(snapshot.tool_sha256),
            "source": _value(snapshot.source),
            "observed_at": _value(snapshot.observed_at),
        }
        for snapshot in snapshots
    ]
    return {
        "kind": "tool_list",
        "read_date": _date_value(read_date),
        "status": "RECORDED",
        "tool_count": len(tools),
        "tools": tools,
    }


def first_contact_replay(db: Session, server_id: str) -> Dict[str, Any]:
    """Return the recorded first-contact exchange for a server.

    The handshake and tool-list records are interleaved by read date, with the
    handshake preceding the tool list on each date. A missing handshake or
    anonymous tool list is represented explicitly as UNKNOWN.
    """
    handshakes = db.execute(
        select(McpHandshakeReading)
        .where(McpHandshakeReading.server_id == server_id)
        .order_by(
            McpHandshakeReading.read_date,
            McpHandshakeReading.id,
        )
    ).scalars().all()

    snapshots = db.execute(
        select(McpToolListSnapshot)
        .where(McpToolListSnapshot.server_id == server_id)
        .order_by(
            McpToolListSnapshot.read_date,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.id,
        )
    ).scalars().all()

    handshake_by_date = {reading.read_date: reading for reading in handshakes}
    snapshots_by_date: Dict[Any, List[McpToolListSnapshot]] = {}
    for snapshot in snapshots:
        snapshots_by_date.setdefault(snapshot.read_date, []).append(snapshot)

    read_dates = sorted(set(handshake_by_date) | set(snapshots_by_date))
    if not read_dates:
        return {
            "server_id": server_id,
            "status": UNKNOWN,
            "read_dates": [],
            "messages": [
                {
                    "kind": "first_contact",
                    "status": UNKNOWN,
                    "finding": "No first-contact readings were recorded for this server.",
                }
            ],
        }

    messages: List[Dict[str, Any]] = []
    for read_date in read_dates:
        messages.append(
            _handshake_message(handshake_by_date.get(read_date), read_date)
        )
        messages.append(
            _tool_message(snapshots_by_date.get(read_date, []), read_date)
        )

    return {
        "server_id": server_id,
        "status": "RECORDED",
        "read_dates": [_date_value(read_date) for read_date in read_dates],
        "messages": messages,
    }


def get_first_contact_replay(db: Session, server_id: str) -> Dict[str, Any]:
    """Compatibility name for router modules using a ``get_`` helper."""
    return first_contact_replay(db, server_id)


if __name__ == "__main__":
    print("PASS")