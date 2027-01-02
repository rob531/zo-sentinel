"""Logic for the handshake capabilities key inventory API."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading, McpServerRegistry


ReadingRow = Tuple[Any, ...]
RegistryRow = Tuple[Any, ...]


def _as_timestamp(value: Any) -> datetime | date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                return date.fromisoformat(text[:10])
            except ValueError:
                return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    return None


def _timestamp_text(value: Any) -> str | None:
    timestamp = _as_timestamp(value)
    if timestamp is None:
        return None
    if isinstance(timestamp, datetime):
        return timestamp.isoformat()
    return timestamp.isoformat()


def _timestamp_key(value: Any) -> datetime | date | None:
    return _as_timestamp(value)


def _capabilities_object(value: Any) -> Mapping[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, Mapping):
        return value
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, Mapping) else None


def _build_inventory(
    reading_rows: Iterable[ReadingRow],
    registry_rows: Iterable[RegistryRow],
) -> Dict[str, Any]:
    registry_labels: Dict[str, str] = {}
    for server_id, name, registry_source in registry_rows:
        if server_id is None:
            continue
        label = name or registry_source or str(server_id)
        registry_labels[str(server_id)] = str(label)

    key_readings: Dict[str, int] = {}
    key_servers: Dict[str, set[str]] = {}
    key_first_seen: Dict[str, Any] = {}
    key_last_seen: Dict[str, Any] = {}
    all_dates: List[datetime | date] = []
    readings_without_capabilities = 0
    total_readings = 0

    for (
        server_id,
        read_date,
        capabilities,
        observed_at,
    ) in reading_rows:
        total_readings += 1
        read_timestamp = _timestamp_key(read_date)
        observed_timestamp = _timestamp_key(observed_at)
        if read_timestamp is not None:
            all_dates.append(read_timestamp)
        seen_timestamp = observed_timestamp or read_timestamp

        capability_object = _capabilities_object(capabilities)
        if not capability_object:
            readings_without_capabilities += 1
            continue

        server_key = str(server_id) if server_id is not None else ""
        # Registry names are used as labels when available, while the server id
        # remains the identity used for the distinct-server count.
        server_identity = server_key
        if not server_key:
            server_identity = registry_labels.get(server_key, server_key)

        for capability_key in capability_object.keys():
            key = str(capability_key)
            key_readings[key] = key_readings.get(key, 0) + 1
            key_servers.setdefault(key, set()).add(server_identity)

            if seen_timestamp is not None:
                previous_first = _timestamp_key(key_first_seen.get(key))
                previous_last = _timestamp_key(key_last_seen.get(key))
                if previous_first is None or seen_timestamp < previous_first:
                    key_first_seen[key] = seen_timestamp
                if previous_last is None or seen_timestamp > previous_last:
                    key_last_seen[key] = seen_timestamp

    keys = []
    for key in sorted(key_readings):
        keys.append(
            {
                "key": key,
                "reading_count": key_readings[key],
                "server_count": len(key_servers[key]),
                "first_seen": _timestamp_text(key_first_seen.get(key)),
                "last_seen": _timestamp_text(key_last_seen.get(key)),
            }
        )

    if len(all_dates) >= 2:
        first_date = min(all_dates)
        last_date = max(all_dates)
        if isinstance(first_date, datetime) and isinstance(last_date, datetime):
            window_days = max(0, (last_date - first_date).days)
        elif isinstance(first_date, date) and isinstance(last_date, date):
            window_days = max(0, (last_date - first_date).days)
        else:
            window_days = 0
    else:
        window_days = 0

    return {
        "keys": keys,
        "total_keys": len(keys),
        "total_readings": total_readings,
        "readings_without_capabilities": readings_without_capabilities,
        "window_days": window_days,
    }


def get_capabilities_key_inventory(db: Session) -> Dict[str, Any]:
    """Return the top-level capabilities keys observed in handshake readings."""
    reading_rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.read_date,
            McpHandshakeReading.capabilities,
            McpHandshakeReading.observed_at,
        )
    ).all()
    registry_rows = db.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
        )
    ).all()
    return _build_inventory(reading_rows, registry_rows)


def get_handshake_capabilities_key_inventory(db: Session) -> Dict[str, Any]:
    """Compatibility name for the handshake capabilities key inventory."""
    return get_capabilities_key_inventory(db)


def capabilities_key_inventory(db: Session) -> Dict[str, Any]:
    """Compatibility name for the capabilities key inventory."""
    return get_capabilities_key_inventory(db)


def get_key_inventory(db: Session) -> Dict[str, Any]:
    """Compatibility name for the capabilities key inventory."""
    return get_capabilities_key_inventory(db)


def _self_test() -> None:
    rows = [
        ("server-1", "2025-01-01", {"tools": {}, "resources": {}}, "2025-01-01T00:00:00Z"),
        ("server-2", "2025-01-02", {"tools": {}}, "2025-01-02T00:00:00Z"),
        ("server-1", "2025-01-03", None, "2025-01-03T00:00:00Z"),
    ]
    registry = [
        ("server-1", "First server", "local"),
        ("server-2", "Second server", "local"),
    ]
    result = _build_inventory(rows, registry)
    tools = next(item for item in result["keys"] if item["key"] == "tools")
    assert tools["reading_count"] == 2
    assert tools["server_count"] == 2
    assert result["readings_without_capabilities"] == 1
    assert result["total_readings"] == 3
    assert result["total_keys"] == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()