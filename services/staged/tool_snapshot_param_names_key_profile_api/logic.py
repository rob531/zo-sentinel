"""logic.py -- read-only profiling of tool snapshot parameter-name key shapes."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Sequence, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


SnapshotRow = Tuple[str, str, Any]
ProfileGroup = Dict[str, Any]


def _decode_param_names(value: Any) -> Mapping[str, Any]:
    """Return a JSON object for a snapshot value, or an empty object."""
    if value is None:
        return {}

    decoded = value
    if isinstance(value, (str, bytes, bytearray)):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return {}

    if isinstance(decoded, Mapping):
        return decoded
    return {}


def _key_signature(value: Any) -> Tuple[str, List[str]]:
    """Build the canonical signature and key list for one snapshot value."""
    obj = _decode_param_names(value)
    keys = sorted(str(key) for key in obj.keys())
    return ",".join(keys), keys


def _profile_rows(rows: Iterable[SnapshotRow], sampled: int | None = None) -> List[ProfileGroup]:
    """Profile decoded snapshot rows and return the top 50 groups."""
    groups: Dict[str, Dict[str, Any]] = {}
    servers: Dict[str, set] = defaultdict(set)
    row_count = 0

    for row in rows:
        server_id, _tool_name, param_names = row
        row_count += 1
        signature, keys = _key_signature(param_names)

        if signature not in groups:
            groups[signature] = {
                "signature": signature,
                "param_names": keys,
                "count": 0,
            }
        groups[signature]["count"] += 1
        if server_id is not None:
            servers[signature].add(server_id)

    total = row_count if sampled is None else sampled
    profiles: List[ProfileGroup] = []
    for signature, group in groups.items():
        profile = dict(group)
        profile["server_count"] = len(servers[signature])
        profile["pct"] = round((profile["count"] * 100.0 / total), 2) if total else 0.0
        profiles.append(profile)

    profiles.sort(key=lambda item: (-item["count"], item["signature"]))
    return profiles[:50]


def get_param_names_key_profile(db: Session, limit: int = 5000) -> Dict[str, Any]:
    """Profile top-level param_names keys across sampled tool-list snapshots."""
    bounded_limit = max(1, min(int(limit), 50000))
    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.param_names,
        ).limit(bounded_limit)
    ).all()

    normalized_rows = [
        (server_id, tool_name, param_names)
        for server_id, tool_name, param_names in rows
    ]
    profiles = _profile_rows(normalized_rows, sampled=len(normalized_rows))
    return {
        "sampled": len(normalized_rows),
        "profiles": profiles,
    }


def build_param_names_key_profile(db: Session, limit: int = 5000) -> Dict[str, Any]:
    """Compatibility wrapper for the profile computation."""
    return get_param_names_key_profile(db, limit)


if __name__ == "__main__":
    _rows = [
        ("server-a", "tool-a", '{"alpha": 1, "beta": 2}'),
        ("server-b", "tool-b", {"beta": 3, "alpha": 4}),
        ("server-a", "tool-c", '{"alpha": 5}'),
        ("server-c", "tool-d", None),
    ]
    _result = {
        "sampled": len(_rows),
        "profiles": _profile_rows(_rows, sampled=len(_rows)),
    }
    assert _result["sampled"] == 4
    assert next(
        profile for profile in _result["profiles"]
        if profile["signature"] == "alpha,beta"
    )["count"] == 2
    assert next(
        profile for profile in _result["profiles"]
        if profile["signature"] == ""
    )["count"] == 1
    print("PASS")