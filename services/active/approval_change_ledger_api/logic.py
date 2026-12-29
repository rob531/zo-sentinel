"""Data and computation layer for the approval change ledger API."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Any, Dict, Iterable, List, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpToolListSnapshot


UNKNOWN = "UNKNOWN"


def _date_key(value: Any) -> str:
    if value is None:
        return UNKNOWN
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def _parse_since(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return text


def _normalise_value(value: Any) -> Any:
    if value is None:
        return UNKNOWN
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _normalise_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_normalise_value(v) for v in value]
    return str(value)


def _words(value: Any) -> List[str]:
    value = _normalise_value(value)
    if value == UNKNOWN:
        return []
    if not isinstance(value, str):
        value = json.dumps(value, sort_keys=True, ensure_ascii=False)
    return value.split()


def word_diff(before: Any, after: Any) -> Dict[str, List[str]]:
    """Return a word-level diff while representing absent values as UNKNOWN."""
    before_words = _words(before)
    after_words = _words(after)
    matcher = SequenceMatcher(a=before_words, b=after_words, autojunk=False)
    added: List[str] = []
    removed: List[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed.extend(before_words[i1:i2])
        if tag in ("replace", "insert"):
            added.extend(after_words[j1:j2])
    return {"added": added, "removed": removed}


def _value_diff(before: Any, after: Any) -> Dict[str, Any]:
    return {
        "baseline": _normalise_value(before),
        "current": _normalise_value(after),
        "word_diff": word_diff(before, after),
    }


def _as_mapping(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _tool_values(row: Optional[McpToolListSnapshot]) -> Dict[str, Any]:
    if row is None:
        return {
            "text": UNKNOWN,
            "title": UNKNOWN,
            "parameters": UNKNOWN,
            "hints": UNKNOWN,
        }
    return {
        "text": row.description,
        "title": row.title,
        "parameters": _as_mapping(row.param_names),
        "hints": _as_mapping(row.annotations),
    }


def _handshake_values(row: Optional[McpHandshakeReading]) -> Dict[str, Any]:
    if row is None:
        return {
            "instructions": UNKNOWN,
            "capabilities": UNKNOWN,
            "server_name": UNKNOWN,
            "server_version": UNKNOWN,
            "protocol_version": UNKNOWN,
            "init_status": UNKNOWN,
            "tools_status": UNKNOWN,
        }
    return {
        "instructions": row.instructions,
        "capabilities": _as_mapping(row.capabilities),
        "server_name": row.server_name,
        "server_version": row.server_version,
        "protocol_version": row.protocol_version,
        "init_status": row.init_status,
        "tools_status": row.tools_status,
    }


def _rows_by_date(rows: Iterable[Any]) -> Dict[str, List[Any]]:
    grouped: Dict[str, List[Any]] = {}
    for row in rows:
        grouped.setdefault(_date_key(row.read_date), []).append(row)
    return grouped


def _choose_snapshot(
    grouped: Dict[str, List[Any]], since: Optional[str], latest: bool = False
) -> tuple[Optional[str], Optional[Any]]:
    if not grouped:
        return None, None
    dates = sorted(grouped)
    if since is None:
        chosen = dates[-1] if latest else dates[0]
    else:
        eligible = [item for item in dates if item <= since]
        chosen = eligible[-1] if eligible else None
    if chosen is None:
        return None, None
    candidates = grouped[chosen]
    return chosen, candidates[0] if len(candidates) == 1 else candidates


def _snapshot_for_date(
    grouped: Dict[str, List[Any]], chosen_date: Optional[str], tool_name: str
) -> Optional[Any]:
    if chosen_date is None:
        return None
    for row in grouped.get(chosen_date, []):
        if row.tool_name == tool_name:
            return row
    return None


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    ).encode("utf-8")


def _secret() -> bytes:
    return os.environ.get(
        "APPROVAL_CHANGE_LEDGER_SECRET",
        "approval-change-ledger-local-receipt-key",
    ).encode("utf-8")


def signed_approval_receipt(
    server_id: str, baseline_date: Optional[str], current_date: Optional[str], payload: Any
) -> Dict[str, Any]:
    """Create a deterministic HMAC-SHA256 receipt for a read-only change set."""
    receipt_payload = {
        "server_id": server_id,
        "baseline_date": baseline_date or UNKNOWN,
        "current_date": current_date or UNKNOWN,
        "payload": payload,
    }
    signature = hmac.new(_secret(), _canonical(receipt_payload), hashlib.sha256).hexdigest()
    return {
        "algorithm": "HMAC-SHA256",
        "payload": receipt_payload,
        "signature": signature,
    }


def build_change_ledger(
    db: Session, server_id: str, since: Optional[str] = None
) -> Dict[str, Any]:
    """Build a read-only ledger comparing the dated baseline and latest snapshots."""
    since_key = _parse_since(since)

    tool_rows = list(
        db.execute(
            select(McpToolListSnapshot)
            .where(McpToolListSnapshot.server_id == server_id)
            .order_by(
                McpToolListSnapshot.read_date.asc(),
                McpToolListSnapshot.tool_name.asc(),
            )
        )
        .scalars()
        .all()
    )
    handshake_rows = list(
        db.execute(
            select(McpHandshakeReading)
            .where(McpHandshakeReading.server_id == server_id)
            .order_by(McpHandshakeReading.read_date.asc())
        )
        .scalars()
        .all()
    )

    tools_by_date = _rows_by_date(tool_rows)
    handshakes_by_date = _rows_by_date(handshake_rows)
    tool_dates = sorted(tools_by_date)
    handshake_dates = sorted(handshakes_by_date)

    if tool_dates:
        if since_key is None:
            baseline_date = tool_dates[0]
        else:
            eligible = [item for item in tool_dates if item <= since_key]
            baseline_date = eligible[-1] if eligible else None
        current_date = tool_dates[-1]
    else:
        baseline_date = None
        current_date = None

    baseline_tools = tools_by_date.get(baseline_date or "", [])
    current_tools = tools_by_date.get(current_date or "", [])
    baseline_map = {row.tool_name: row for row in baseline_tools}
    current_map = {row.tool_name: row for row in current_tools}
    tool_names = sorted(set(baseline_map) | set(current_map))

    changes: List[Dict[str, Any]] = []
    for tool_name in tool_names:
        before = _tool_values(baseline_map.get(tool_name))
        after = _tool_values(current_map.get(tool_name))
        fields = {
            "text": _value_diff(before["text"], after["text"]),
            "title": _value_diff(before["title"], after["title"]),
            "parameters": _value_diff(
                before["parameters"], after["parameters"]
            ),
            "hints": _value_diff(before["hints"], after["hints"]),
        }
        changed = any(
            fields[field]["baseline"] != fields[field]["current"]
            for field in ("text", "title", "parameters", "hints")
        )
        if tool_name not in baseline_map:
            status = "added"
        elif tool_name not in current_map:
            status = "removed"
        else:
            status = "changed" if changed else "unchanged"
        changes.append(
            {
                "tool_name": tool_name,
                "status": status,
                "baseline": {
                    "text": before["text"],
                    "title": before["title"],
                    "parameters": before["parameters"],
                    "hints": before["hints"],
                },
                "current": {
                    "text": after["text"],
                    "title": after["title"],
                    "parameters": after["parameters"],
                    "hints": after["hints"],
                },
                "fields": fields,
            }
        )

    baseline_handshake_date = baseline_date
    current_handshake_date = current_date
    baseline_handshake = None
    current_handshake = None
    if handshake_dates:
        if since_key is None:
            baseline_handshake_date = handshake_dates[0]
        else:
            eligible = [item for item in handshake_dates if item <= since_key]
            baseline_handshake_date = eligible[-1] if eligible else None
        current_handshake_date = handshake_dates[-1]
        baseline_handshake = handshakes_by_date.get(baseline_handshake_date or "", [None])[0]
        current_handshake = handshakes_by_date.get(current_handshake_date or "", [None])[0]

    before_handshake = _handshake_values(baseline_handshake)
    after_handshake = _handshake_values(current_handshake)
    handshake_fields = {
        field: _value_diff(before_handshake[field], after_handshake[field])
        for field in before_handshake
    }
    handshake = {
        "baseline_date": baseline_handshake_date or UNKNOWN,
        "current_date": current_handshake_date or UNKNOWN,
        "baseline": before_handshake,
        "current": after_handshake,
        "fields": handshake_fields,
        "status": (
            "unknown"
            if baseline_handshake is None and current_handshake is None
            else "changed"
            if before_handshake != after_handshake
            else "unchanged"
        ),
    }

    ledger = {
        "server_id": server_id,
        "since": since_key or UNKNOWN,
        "baseline_date": baseline_date or UNKNOWN,
        "current_date": current_date or UNKNOWN,
        "changes": changes,
        "handshake": handshake,
    }
    ledger["receipt"] = signed_approval_receipt(
        server_id,
        baseline_date,
        current_date,
        {"changes": changes, "handshake": handshake},
    )
    return ledger


def get_changes(
    server_id: str,
    since: Optional[str] = None,
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    """FastAPI-facing entry point using the application's real SQLAlchemy session."""
    return build_change_ledger(db, server_id, since)


if __name__ == "__main__":
    assert _normalise_value(None) == UNKNOWN
    assert word_diff("old text", "new text") == {
        "added": ["new", "text"],
        "removed": ["old", "text"],
    }
    assert _value_diff(None, None)["word_diff"] == {"added": [], "removed": []}
    print("PASS")