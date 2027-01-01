"""logic.py -- tool SHA-256 reuse analysis over real MCP tool snapshots."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpToolListSnapshot


ToolSnapshotRow = Tuple[Any, Any, Any, Any]


def _as_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


def _timestamp_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    timestamp = _as_timestamp(value)
    if timestamp is not None:
        return timestamp.isoformat()
    return str(value)


def compute_tool_sha256_reuse(
    rows: Iterable[ToolSnapshotRow],
    *,
    days: int = 30,
    limit: int = 50,
) -> Dict[str, Any]:
    """Compute cross-server reuse for MCP tool SHA-256 values.

    A SHA-256 is reused when it is observed for at least two distinct
    ``server_id`` values.  The returned series contains only reused hashes and
    is ordered by descending server count, then by hash for deterministic ties.
    """
    groups: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        server_id, tool_name, tool_sha256, observed_at = row
        if tool_sha256 is None:
            continue
        sha = str(tool_sha256).strip()
        if not sha:
            continue

        group = groups.setdefault(
            sha,
            {
                "servers": set(),
                "tool_name": tool_name,
                "first_seen_value": None,
                "last_seen_value": None,
                "first_seen_at": None,
                "last_seen_at": None,
            },
        )
        if server_id is not None:
            group["servers"].add(str(server_id))

        if group["tool_name"] in (None, "") and tool_name not in (None, ""):
            group["tool_name"] = tool_name

        observed_timestamp = _as_timestamp(observed_at)
        if observed_timestamp is not None:
            if group["first_seen_at"] is None or observed_timestamp < group["first_seen_at"]:
                group["first_seen_at"] = observed_timestamp
                group["first_seen_value"] = observed_at
            if group["last_seen_at"] is None or observed_timestamp > group["last_seen_at"]:
                group["last_seen_at"] = observed_timestamp
                group["last_seen_value"] = observed_at
        elif group["first_seen_value"] is None:
            group["first_seen_value"] = observed_at
            group["last_seen_value"] = observed_at

    reused: List[Dict[str, Any]] = []
    for sha, group in groups.items():
        servers = sorted(group["servers"])
        if len(servers) < 2:
            continue
        reused.append(
            {
                "tool_sha256": sha,
                "tool_name": group["tool_name"],
                "server_count": len(servers),
                "servers": servers,
                "first_seen": _timestamp_text(group["first_seen_value"]),
                "last_seen": _timestamp_text(group["last_seen_value"]),
            }
        )

    reused.sort(key=lambda item: (-item["server_count"], item["tool_sha256"]))
    reused_sha_count = len(reused)
    series = reused[: max(0, int(limit))]

    return {
        "days": int(days),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "reused_sha_count": reused_sha_count,
        "reused_tool_count": reused_sha_count,
        "series": series,
    }


def fetch_tool_sha256_reuse_rows(
    db: Session,
    *,
    days: int = 30,
) -> List[ToolSnapshotRow]:
    """Read the real snapshot table for the requested observation window."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max(0, int(days)))
    result = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.tool_name,
            McpToolListSnapshot.tool_sha256,
            McpToolListSnapshot.observed_at,
        )
        .where(McpToolListSnapshot.observed_at >= cutoff)
        .order_by(McpToolListSnapshot.observed_at.asc())
    )
    return [(row[0], row[1], row[2], row[3]) for row in result.all()]


def compute_tool_sha256_reuse_from_db(
    db: Session,
    *,
    days: int = 30,
    limit: int = 50,
) -> Dict[str, Any]:
    """Read real snapshots and compute the reuse report."""
    rows = fetch_tool_sha256_reuse_rows(db, days=days)
    return compute_tool_sha256_reuse(rows, days=days, limit=limit)


if __name__ == "__main__":
    sample_rows = [
        ("server-a", "search", "abc123", datetime(2024, 1, 1, tzinfo=timezone.utc)),
        ("server-b", "search", "abc123", datetime(2024, 1, 2, tzinfo=timezone.utc)),
        ("server-c", "unique", "def456", datetime(2024, 1, 3, tzinfo=timezone.utc)),
    ]
    report = compute_tool_sha256_reuse(sample_rows, days=30, limit=50)
    assert report["reused_sha_count"] == 1
    assert report["reused_tool_count"] == 1
    assert report["series"][0]["tool_sha256"] == "abc123"
    assert report["series"][0]["server_count"] == 2
    assert report["series"][0]["servers"] == ["server-a", "server-b"]
    print("PASS")