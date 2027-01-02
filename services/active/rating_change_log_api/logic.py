"""Public, read-only, hash-chained log of rating changes.

score_change_events stores one row per axis-label flip (migration 0009). The
table has no hash columns, so the chain is derived at read time, one chain per
UTC day, from the PUBLIC fields only. Anyone can recompute it from the entries
they were served (see verify_entries) and keep a copy of a day's chain_head;
a later served entry that no longer reproduces that head was altered.

Honest limit: the chain is computed by this server from the table, so it proves
nothing on its own about a day nobody archived. It makes alteration detectable
by anyone who recorded the head, it does not prevent it.

Deliberately NOT published: run_id, p_top values, scored_at. Only the label
change, the axis, the model version and when it was recorded.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import text

PUBLIC_FIELDS = (
    "event_id", "server_id", "axis_name", "model_version",
    "prev_label", "new_label", "event_ts",
)
DEFAULT_LIMIT = 1000
MAX_LIMIT = 5000


def genesis_hash(seed: str) -> str:
    return hashlib.sha256(f"rating-change-log|{seed}".encode("utf-8")).hexdigest()


def canonical_line(entry: Dict[str, Any]) -> str:
    """Canonical JSON of the public fields, the exact bytes that are hashed."""
    values = {k: entry.get(k) for k in PUBLIC_FIELDS}
    return json.dumps(values, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def chain_hash(previous_hash: str, line: str) -> str:
    return hashlib.sha256(f"{previous_hash}\n{line}".encode("utf-8")).hexdigest()


def verify_entries(seed: str, entries: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Recompute the chain over served entries (from position 1). `seed` is the
    served `genesis_seed` (the date, or date|server_id). Returns
    {"ok": bool, "head": str, "broken_at": position|None}. Third-party check."""
    previous = genesis_hash(seed)
    head = previous
    for position, entry in enumerate(entries, start=1):
        if entry.get("prev_hash") != previous:
            return {"ok": False, "head": head, "broken_at": position}
        expected = chain_hash(previous, canonical_line(entry))
        if entry.get("hash") != expected:
            return {"ok": False, "head": head, "broken_at": position}
        previous = head = expected
    return {"ok": True, "head": head, "broken_at": None}


def parse_day(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _range(day: date):
    start = datetime(day.year, day.month, day.day)
    return start, start + timedelta(days=1)


def get_day_log(
    session: Any,
    day_str: str,
    server_id: Optional[str] = None,
    after_position: int = 0,
    limit: int = DEFAULT_LIMIT,
) -> Dict[str, Any]:
    """Chain for one UTC day (optionally one server, a separate chain labelled by
    `scope`). The chain always runs over the whole day; `after_position`/`limit`
    only window what is returned."""
    day = parse_day(day_str)
    day_str = day.isoformat()
    limit = min(MAX_LIMIT, max(1, int(limit or DEFAULT_LIMIT)))
    after_position = max(0, int(after_position or 0))
    start, end = _range(day)

    sql = (
        "SELECT id, server_id, axis_name, model_version, prev_label, new_label, event_ts "
        "FROM score_change_events WHERE event_ts >= :start AND event_ts < :end "
        + ("AND server_id = :server_id " if server_id else "")
        + "ORDER BY id ASC"
    )
    params: Dict[str, Any] = {"start": start, "end": end}
    if server_id:
        params["server_id"] = server_id

    scope = f"server:{server_id}" if server_id else "all"
    seed = f"{day_str}|{server_id}" if server_id else day_str
    previous = genesis_hash(seed)
    entries: List[Dict[str, Any]] = []
    total = 0
    for row in session.execute(text(sql), params).mappings():
        total += 1
        entry = {
            "event_id": int(row["id"]),
            "server_id": row["server_id"],
            "axis_name": row["axis_name"],
            "model_version": row["model_version"],
            "prev_label": row["prev_label"],
            "new_label": row["new_label"],
            "event_ts": _iso(row["event_ts"]),
        }
        current = chain_hash(previous, canonical_line(entry))
        if total > after_position and len(entries) < limit:
            entry.update({"position": total, "prev_hash": previous, "hash": current})
            entries.append(entry)
        previous = current

    if total == 0:
        return {
            "date": day_str, "scope": scope, "status": "UNKNOWN",
            "finding": "No rating-change records were found for this day. "
                       "That is not a statement that no rating changed.",
            "record_count": None, "entries": [], "chain_head": None,
        }
    return {
        "date": day_str, "scope": scope, "status": "FOUND",
        "record_count": total,
        "returned": len(entries),
        "next_after_position": (
            entries[-1]["position"] if entries and entries[-1]["position"] < total else None
        ),
        "genesis_seed": seed,
        "chain_head": previous,
        "entries": entries,
        "verify": "hash = sha256(prev_hash + '\\n' + canonical_json(event_id, server_id, "
                  "axis_name, model_version, prev_label, new_label, event_ts)); first "
                  "prev_hash = sha256('rating-change-log|' + genesis_seed); keep "
                  "chain_head to detect later alteration.",
    }


def get_latest(session: Any) -> Dict[str, Any]:
    latest = session.execute(text("SELECT MAX(event_ts) FROM score_change_events")).scalar()
    if latest is None:
        return {"status": "UNKNOWN", "finding": "No rating-change records were found.",
                "latest_event_ts": None, "latest_date": None, "log_url": None}
    iso = _iso(latest)
    day = iso[:10]
    return {"status": "FOUND", "latest_event_ts": iso, "latest_date": day,
            "log_url": f"/api/rating-changes/log/{day}"}
