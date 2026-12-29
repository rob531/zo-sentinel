"""Approval change ledger computation over the real application data layer."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import (
    McpHandshakeReading,
    McpServerRegistry,
    McpToolListSnapshot,
)

__all__ = ["get_approval_change_ledger"]

_MAX_ITEMS = 200
_WORD_RE = re.compile(r"\S+|\s+")


def _parse_read_date(value: str) -> str:
    """Validate the date format used by the snapshot tables."""
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("since must be a YYYY-MM-DD string")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("since must be a YYYY-MM-DD string") from exc
    if parsed.strftime("%Y-%m-%d") != value:
        raise ValueError("since must be a YYYY-MM-DD string")
    return value


def _json_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (list, dict, str, int, float, bool)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError, json.JSONDecodeError):
        return str(value)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _row_kind(source: Optional[str], description: Any, param_names: Any, annotations: Any) -> str:
    """Return DETAILED or NAMES_ONLY for one snapshot row."""
    if source and source.startswith("a2ui_"):
        return "NAMES_ONLY"
    if source and source.startswith("mcpsec_"):
        return "DETAILED"
    if description is None and param_names is None and annotations is None:
        return "NAMES_ONLY"
    return "DETAILED"


def _word_diff(before: Any, after: Any) -> Dict[str, Any]:
    before_text = "" if before is None else str(before)
    after_text = "" if after is None else str(after)
    before_words = _WORD_RE.findall(before_text)
    after_words = _WORD_RE.findall(after_text)

    import difflib

    matcher = difflib.SequenceMatcher(a=before_words, b=after_words)
    added: List[str] = []
    removed: List[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed.extend(before_words[i1:i2])
        if tag in ("replace", "insert"):
            added.extend(after_words[j1:j2])
    return {
        "before": before,
        "after": after,
        "added_words": added,
        "removed_words": removed,
    }


def _snapshot_map(rows: Sequence[Any]) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        source = getattr(row, "source", None)
        description = getattr(row, "description", None)
        param_names = _json_value(getattr(row, "param_names", None))
        annotations = _json_value(getattr(row, "annotations", None))
        result[getattr(row, "tool_name")] = {
            "tool_name": getattr(row, "tool_name"),
            "source": source,
            "kind": _row_kind(source, description, param_names, annotations),
            "description": description,
            "title": getattr(row, "title", None),
            "param_names": param_names,
            "annotations": annotations,
            "tool_sha256": getattr(row, "tool_sha256", None),
        }
    return result


def _handshake_value(row: Any, field: str, missing_state: str = "UNKNOWN") -> Any:
    value = getattr(row, field, None)
    return value if value is not None else missing_state


def _receipt_signature(payload: Dict[str, Any]) -> str:
    key = os.environ.get("APPROVAL_CHANGE_LEDGER_SIGNING_KEY", "approval-change-ledger")
    encoded = _canonical(payload).encode("utf-8")
    return hmac.new(key.encode("utf-8"), encoded, hashlib.sha256).hexdigest()


def get_approval_change_ledger(
    session: Session,
    server_id: str,
    since: Optional[str] = None,
) -> Dict[str, Any]:
    """Return the tool-list change ledger and a signed approval receipt.

    The ledger compares the snapshot at ``since`` (or the latest earlier
    snapshot) with the latest snapshot for the server.  A names-only snapshot
    is never treated as evidence that tool details were removed.
    """
    if not isinstance(server_id, str) or not server_id.strip():
        raise ValueError("server_id must be a non-empty string")
    if since is not None:
        since = _parse_read_date(since)

    date_rows = session.execute(
        select(McpToolListSnapshot.read_date, func.count())
        .where(McpToolListSnapshot.server_id == server_id)
        .group_by(McpToolListSnapshot.read_date)
        .order_by(McpToolListSnapshot.read_date)
    ).all()
    dates = [str(row[0]) for row in date_rows]
    date_counts = {str(row[0]): int(row[1]) for row in date_rows}

    if not dates:
        registry = session.execute(
            select(McpServerRegistry).where(McpServerRegistry.server_id == server_id)
        ).scalar_one_or_none()
        receipt_body = {
            "server_id": server_id,
            "approval_status": getattr(registry, "verdict", None) or "UNKNOWN",
            "from_read_date": None,
            "to_read_date": None,
            "tool_count_before": "UNKNOWN",
            "tool_count_after": "UNKNOWN",
        }
        receipt = dict(receipt_body)
        receipt["algorithm"] = "HMAC-SHA256"
        receipt["signature"] = _receipt_signature(receipt_body)
        return {
            "server_id": server_id,
            "since": since,
            "status": "UNKNOWN",
            "reason": "NO_SNAPSHOT",
            "from_snapshot": None,
            "to_snapshot": None,
            "changes": [],
            "handshake": None,
            "handshakes": [],
            "approval": receipt_body,
            "approval_receipt": receipt,
            "truncated": False,
        }

    baseline_date: Optional[str] = None
    current_date: Optional[str] = None
    if since is not None:
        if since in dates:
            baseline_date = since
            later = [date for date in dates if date > since]
            current_date = later[-1] if later else since
        else:
            earlier = [date for date in dates if date < since]
            baseline_date = earlier[-1] if earlier else dates[0]
            current_date = dates[-1]
    else:
        if len(dates) >= 2:
            baseline_date = dates[-2]
            current_date = dates[-1]
        else:
            baseline_date = dates[0]
            current_date = dates[0]

    selected_dates = {baseline_date, current_date}
    snapshot_rows = session.execute(
        select(McpToolListSnapshot).where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date.in_(selected_dates),
        )
    ).scalars().all()
    before_rows = [row for row in snapshot_rows if row.read_date == baseline_date]
    after_rows = [row for row in snapshot_rows if row.read_date == current_date]
    before = _snapshot_map(before_rows)
    after = _snapshot_map(after_rows)

    changes: List[Dict[str, Any]] = []
    all_tool_names = sorted(set(before) | set(after))
    for tool_name in all_tool_names:
        old = before.get(tool_name)
        new = after.get(tool_name)
        if old is None:
            changes.append({
                "tool_name": tool_name,
                "status": "ADDED",
                "kind": new["kind"],
                "diff": {},
            })
            continue
        if new is None:
            changes.append({
                "tool_name": tool_name,
                "status": "REMOVED",
                "kind": old["kind"],
                "diff": {},
            })
            continue
        if old["kind"] != new["kind"]:
            changes.append({
                "tool_name": tool_name,
                "status": "NOT_COMPARABLE",
                "kind": "MIXED",
                "diff": {},
                "reason": "NAMES_ONLY_SNAPSHOT_HAS_NO_DETAILS",
            })
            continue

        diff: Dict[str, Any] = {}
        if old["kind"] == "DETAILED":
            for field in ("description", "title"):
                if old[field] != new[field]:
                    diff[field] = _word_diff(old[field], new[field])
            for field in ("param_names", "annotations"):
                if _canonical(old[field]) != _canonical(new[field]):
                    diff[field] = _word_diff(_canonical(old[field]), _canonical(new[field]))
                    diff[field]["before"] = old[field]
                    diff[field]["after"] = new[field]
            if old["tool_sha256"] != new["tool_sha256"]:
                diff["tool_sha256"] = {
                    "before": old["tool_sha256"],
                    "after": new["tool_sha256"],
                }
        changes.append({
            "tool_name": tool_name,
            "status": "CHANGED" if diff else "UNCHANGED",
            "kind": old["kind"],
            "diff": diff,
        })

    handshake_rows = session.execute(
        select(McpHandshakeReading)
        .where(McpHandshakeReading.server_id == server_id)
        .order_by(McpHandshakeReading.read_date)
    ).scalars().all()
    handshakes: List[Dict[str, Any]] = []
    for row in handshake_rows:
        source = row.source or ""
        not_recorded = source.startswith("mcpsec_")
        handshakes.append({
            "read_date": row.read_date,
            "init_status": _handshake_value(row, "init_status"),
            "tools_status": _handshake_value(row, "tools_status"),
            "protocol_version": row.protocol_version if row.protocol_version is not None else (
                "NOT_RECORDED" if not_recorded else "UNKNOWN"
            ),
            "instructions": row.instructions if row.instructions is not None else (
                "NOT_RECORDED" if not_recorded else "UNKNOWN"
            ),
            "tool_count": row.tool_count if row.tool_count is not None else "UNKNOWN",
            "anonymous_answer": "UNKNOWN" if row.tool_count is None else "RECORDED",
            "sign_in_requested": row.init_status in (401, 403),
        })
    handshakes = handshakes[:_MAX_ITEMS]
    latest_handshake = handshakes[-1] if handshakes else None

    registry = session.execute(
        select(McpServerRegistry).where(McpServerRegistry.server_id == server_id)
    ).scalar_one_or_none()
    approval_status = getattr(registry, "verdict", None) or "UNKNOWN"
    receipt_body = {
        "server_id": server_id,
        "approval_status": approval_status,
        "from_read_date": baseline_date,
        "to_read_date": current_date,
        "tool_count_before": date_counts.get(baseline_date, "UNKNOWN"),
        "tool_count_after": date_counts.get(current_date, "UNKNOWN"),
    }
    receipt = dict(receipt_body)
    receipt["algorithm"] = "HMAC-SHA256"
    receipt["signature"] = _receipt_signature(receipt_body)

    changed_count = sum(1 for item in changes if item["status"] == "CHANGED")
    return {
        "server_id": server_id,
        "since": since,
        "status": "OK" if changed_count else "UNCHANGED",
        "reason": None if changed_count else "NO_RECORDED_CHANGES",
        "from_snapshot": {
            "read_date": baseline_date,
            "tool_count": date_counts.get(baseline_date, "UNKNOWN"),
        },
        "to_snapshot": {
            "read_date": current_date,
            "tool_count": date_counts.get(current_date, "UNKNOWN"),
        },
        "changes": changes[:_MAX_ITEMS],
        "handshake": latest_handshake,
        "handshakes": handshakes,
        "approval": receipt_body,
        "approval_receipt": receipt,
        "truncated": len(changes) > _MAX_ITEMS or len(handshake_rows) > _MAX_ITEMS,
    }


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    engine = create_engine("sqlite:///:memory:")
    McpToolListSnapshot.__table__.create(engine)
    McpHandshakeReading.__table__.create(engine)
    McpServerRegistry.__table__.create(engine)
    with Session(engine) as test_session:
        test_session.add_all([
            McpToolListSnapshot(
                server_id="self-test",
                read_date="2026-12-17",
                tool_name="search",
                description="Search indexed documents",
                param_names=["query"],
                annotations={"hint": "Provide a query"},
                tool_sha256="detailed-hash",
                source="mcpsec_self_test",
            ),
            McpToolListSnapshot(
                server_id="self-test",
                read_date="2026-12-23",
                tool_name="search",
                tool_sha256="name-only-hash",
                source="a2ui_self_test",
            ),
            McpHandshakeReading(
                server_id="self-test",
                read_date="2026-12-23",
                init_status=200,
                tools_status=200,
                tool_count=1,
                source="mcpx_self_test",
            ),
        ])
        test_session.commit()
        result = get_approval_change_ledger(test_session, "self-test", "2026-12-17")
        assert result["status"] == "OK"
        assert result["changes"][0]["status"] == "NOT_COMPARABLE"
        assert result["approval_receipt"]["signature"]
        unknown = get_approval_change_ledger(test_session, "missing-server")
        assert unknown["status"] == "UNKNOWN"
    print("PASS")