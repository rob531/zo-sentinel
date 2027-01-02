"""Data and computation layer for axis score coverage."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, Iterable, List, Mapping

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


EXPECTED_AXES = [
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
]


def fetch_coverage_rows(db: Session) -> tuple[list[dict], list[dict]]:
    """Fetch score rows and registry server identifiers from the real app data."""
    score_rows = db.execute(
        select(McpLlmAxisScore.server_id, McpLlmAxisScore.axis_name)
    ).all()
    registry_rows = db.execute(
        select(McpServerRegistry.server_id)
    ).all()

    rows = [
        {"server_id": server_id, "axis_name": axis_name}
        for server_id, axis_name in score_rows
    ]
    registry = [{"server_id": server_id} for (server_id,) in registry_rows]
    return rows, registry


def _value(row: Mapping[str, object] | object, key: str) -> object:
    if isinstance(row, Mapping):
        return row.get(key)
    return getattr(row, key, None)


def compute_coverage(rows: list[dict], registry: list[dict]) -> dict:
    """Compute registry coverage from registry rows and axis score rows."""
    registry_ids: List[str] = []
    seen_registry = set()
    for row in registry:
        server_id = _value(row, "server_id")
        if server_id is None:
            continue
        server_id = str(server_id)
        if server_id not in seen_registry:
            seen_registry.add(server_id)
            registry_ids.append(server_id)

    axes_by_server: Dict[str, set[str]] = {server_id: set() for server_id in registry_ids}
    for row in rows:
        server_id = _value(row, "server_id")
        axis_name = _value(row, "axis_name")
        if server_id is None or axis_name is None:
            continue
        server_id = str(server_id)
        if server_id in axes_by_server:
            axes_by_server[server_id].add(str(axis_name))

    expected = set(EXPECTED_AXES)
    by_axis_count = {str(count): 0 for count in range(len(EXPECTED_AXES) + 1)}
    servers_with_any_axis = 0
    fully_scored_servers = 0
    scored_server_ids = []

    for server_id in registry_ids:
        server_axes = axes_by_server[server_id]
        expected_axis_count = len(server_axes & expected)
        by_axis_count[str(expected_axis_count)] += 1

        if server_axes:
            servers_with_any_axis += 1
            scored_server_ids.append(server_id)
        if expected_axis_count == len(EXPECTED_AXES):
            fully_scored_servers += 1

    missing_axes = {}
    for axis_name in EXPECTED_AXES:
        missing_axes[axis_name] = sum(
            1
            for server_id in scored_server_ids
            if axis_name not in axes_by_server[server_id]
        )

    total_servers = len(registry_ids)
    coverage_pct = (
        (fully_scored_servers / total_servers) * 100.0
        if total_servers
        else 0.0
    )

    return {
        "total_servers": total_servers,
        "servers_with_any_axis": servers_with_any_axis,
        "fully_scored_servers": fully_scored_servers,
        "coverage_pct": float(coverage_pct),
        "by_axis_count": by_axis_count,
        "missing_axes": missing_axes,
        "expected_axes": list(EXPECTED_AXES),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def coverage_for_session(db: Session = Depends(get_session)) -> dict:
    """Fetch the real app data and return its coverage computation."""
    rows, registry = fetch_coverage_rows(db)
    return compute_coverage(rows, registry)


if __name__ == "__main__":
    _test_rows = [
        {"server_id": "full", "axis_name": axis}
        for axis in EXPECTED_AXES
    ] + [
        {"server_id": "partial", "axis_name": axis}
        for axis in EXPECTED_AXES[:3]
    ]
    _test_registry = [
        {"server_id": "full"},
        {"server_id": "partial"},
        {"server_id": "none"},
    ]
    _result = compute_coverage(_test_rows, _test_registry)
    assert _result["total_servers"] == 3
    assert _result["servers_with_any_axis"] == 2
    assert _result["fully_scored_servers"] == 1
    assert _result["by_axis_count"]["3"] == 1
    assert _result["by_axis_count"]["0"] == 1
    assert sum(1 for count in _result["missing_axes"].values() if count > 0) == 4
    print("PASS")