"""Data and computation for the handshake capabilities keys API."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Tuple

from fastapi import Depends
from sqlalchemy import Text, cast, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading


def _parse_capability_keys(value: Any) -> set[str]:
    """Return capability keys from a JSON object, or an empty set."""
    if value is None:
        return set()

    if isinstance(value, bytes):
        value = value.decode("utf-8")

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return set()

    if not isinstance(value, dict):
        return set()

    return {str(key) for key in value.keys()}


def _summarize_rows(
    rows: Iterable[Tuple[Any, Any]],
) -> Dict[str, Any]:
    key_readings: Dict[str, int] = defaultdict(int)
    key_servers: Dict[str, set[str]] = defaultdict(set)
    servers: set[str] = set()
    total_readings = 0
    readings_with_no_capabilities = 0

    for capabilities, server_id in rows:
        total_readings += 1

        if server_id is not None:
            servers.add(str(server_id))

        capability_keys = _parse_capability_keys(capabilities)
        if not capability_keys:
            readings_with_no_capabilities += 1
            continue

        for key in capability_keys:
            key_readings[key] += 1
            if server_id is not None:
                key_servers[key].add(str(server_id))

    keys: List[Dict[str, Any]] = [
        {
            "key": key,
            "readings": key_readings[key],
            "servers": len(key_servers[key]),
        }
        for key in sorted(key_readings)
    ]

    return {
        "total_readings": total_readings,
        "distinct_servers": len(servers),
        "keys": keys,
        "readings_with_no_capabilities": readings_with_no_capabilities,
    }


def capability_keys_summary(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """Summarize capability keys across handshake readings."""
    rows = db.execute(
        select(
            cast(McpHandshakeReading.capabilities, Text),
            McpHandshakeReading.server_id,
        )
    ).all()
    return _summarize_rows(rows)


def summarize_capability_keys(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return capability_keys_summary(db)


def get_capability_keys(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return capability_keys_summary(db)


if __name__ == "__main__":
    sample_rows = [
        ('{"tools":{},"prompts":{}}', "server-a"),
        ('{"resources":{}}', "server-b"),
        (None, "server-a"),
    ]
    result = _summarize_rows(sample_rows)
    assert result["total_readings"] == 3
    assert result["distinct_servers"] == 2
    assert result["readings_with_no_capabilities"] == 1
    assert {item["key"] for item in result["keys"]} == {"tools", "prompts", "resources"}
    print("PASS")