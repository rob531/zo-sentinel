"""Data and computation layer for the action-safety facts API."""
from __future__ import annotations

import json
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading, McpToolListSnapshot
from app.rating_view import reading_listing


UNKNOWN = "UNKNOWN"
MAX_ITEMS = 200


def _validate_read_date(read_date: Optional[str]) -> Optional[str]:
    if read_date is None:
        return None
    if not isinstance(read_date, str) or len(read_date) != 10:
        raise HTTPException(
            status_code=400,
            detail="read_date must be a valid date in YYYY-MM-DD format",
        )
    try:
        parsed = date.fromisoformat(read_date)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="read_date must be a valid date in YYYY-MM-DD format",
        ) from exc
    if parsed.isoformat() != read_date:
        raise HTTPException(
            status_code=400,
            detail="read_date must be a valid date in YYYY-MM-DD format",
        )
    return read_date


def _latest_snapshot_date(session: Session, server_id: str) -> Optional[str]:
    row = session.execute(
        select(
            McpToolListSnapshot.read_date,
            func.count(McpToolListSnapshot.id),
        )
        .where(McpToolListSnapshot.server_id == server_id)
        .group_by(McpToolListSnapshot.read_date)
        .order_by(McpToolListSnapshot.read_date.desc())
        .limit(1)
    ).first()
    return str(row[0]) if row is not None else None


def _latest_handshake_date(session: Session, server_id: str) -> Optional[str]:
    row = session.execute(
        select(
            McpHandshakeReading.read_date,
            func.count(McpHandshakeReading.id),
        )
        .where(McpHandshakeReading.server_id == server_id)
        .group_by(McpHandshakeReading.read_date)
        .order_by(McpHandshakeReading.read_date.desc())
        .limit(1)
    ).first()
    return str(row[0]) if row is not None else None


def _snapshot_count(session: Session, server_id: str, read_date: str) -> int:
    count = session.execute(
        select(func.count(McpToolListSnapshot.id)).where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == read_date,
        )
    ).scalar()
    return int(count or 0)


def _normalise_annotations(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _normalise_bool(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"true", "yes", "1"}:
            return True
        if lowered in {"false", "no", "0"}:
            return False
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    return UNKNOWN


def _idempotent_hint(annotations: Dict[str, Any]) -> Tuple[Any, bool]:
    for key in ("idempotentHint", "idempotent_hint", "idempotent", "retrySafe"):
        if key in annotations:
            value = _normalise_bool(annotations[key])
            if value is not UNKNOWN:
                return value, True
    return UNKNOWN, False


def _undo_tools(annotations: Dict[str, Any]) -> Tuple[List[str], bool]:
    for key in ("undoTools", "undo_tools", "undoTool", "undo_tool", "undo"):
        if key not in annotations:
            continue
        value = annotations[key]
        if isinstance(value, str):
            values = [value]
        elif isinstance(value, (list, tuple, set)):
            values = [str(item) for item in value if item is not None and str(item).strip()]
        else:
            continue
        values = [item.strip() for item in values if item.strip()]
        if values:
            return values, True
    return [], False


def _source_kind(source: Optional[str], annotations: Any) -> str:
    if source and source.startswith("a2ui_"):
        return "names_only"
    if source and source.startswith("mcpsec_"):
        return "detailed"
    if annotations is not None:
        return "detailed"
    return "unknown"


def _sign_in_required(init_status: Any, tools_status: Any) -> Any:
    """True when a status says sign-in is required, False only when the tool list itself was given
    without it, UNKNOWN otherwise. An answered initialize alone is no evidence: a server can answer
    it openly and still demand sign-in for its tools."""
    if init_status in {401, 403} or tools_status in {401, 403}:
        return True
    if tools_status == 200:
        return False
    return UNKNOWN


def _latest_source_date(session: Session, server_id: str, prefix: str) -> Optional[str]:
    """Newest read date holding tool rows whose source starts with `prefix` (mcpsec_ / a2ui_)."""
    row = session.execute(
        select(func.max(McpToolListSnapshot.read_date)).where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.source.like(prefix + "%"),
        )
    ).scalar()
    return str(row) if row is not None else None


def _handshake_facts(reading: Optional[McpHandshakeReading]) -> Dict[str, Any]:
    if reading is None:
        return {
            "init_status": UNKNOWN,
            "tools_status": UNKNOWN,
            "sign_in_required": UNKNOWN,
            "tool_count": UNKNOWN,
            "protocol_version": UNKNOWN,
            "instructions": UNKNOWN,
            "capabilities": UNKNOWN,
        }

    sign_in_required = _sign_in_required(reading.init_status, reading.tools_status)
    capabilities = reading.capabilities
    if capabilities is None:
        capabilities = UNKNOWN
    elif isinstance(capabilities, str):
        try:
            decoded = json.loads(capabilities)
            capabilities = decoded if isinstance(decoded, dict) else UNKNOWN
        except (TypeError, ValueError):
            capabilities = UNKNOWN

    return {
        "init_status": int(reading.init_status) if reading.init_status is not None else UNKNOWN,
        "tools_status": int(reading.tools_status) if reading.tools_status is not None else UNKNOWN,
        "sign_in_required": sign_in_required,
        "tool_count": int(reading.tool_count) if reading.tool_count is not None else UNKNOWN,
        "protocol_version": reading.protocol_version or UNKNOWN,
        "instructions": reading.instructions or UNKNOWN,
        "capabilities": capabilities,
    }


def _names_on(session: Session, server_id: str, read_date: Optional[str]) -> set:
    """Every tool name any read recorded on that day."""
    if read_date is None:
        return set()
    return {
        str(name)
        for name in session.execute(
            select(McpToolListSnapshot.tool_name).where(
                McpToolListSnapshot.server_id == server_id,
                McpToolListSnapshot.read_date == read_date,
            )
        ).scalars()
    }


def _snapshot_rows(
    session: Session, server_id: str, target_date: str, pinned: bool
) -> Tuple[int, List[McpToolListSnapshot]]:
    """Tool rows to answer with, and how many there are.

    With a date asked for: that date's rows. Without: the newest detailed (mcpsec_) read together
    with the newest names-only (a2ui_) read, so a newer names-only list does not hide the recorded
    idempotent/undo facts. A tool in both is answered from the detailed row. The caller dates each
    tool and marks the ones the newest read no longer lists."""
    if pinned:
        rows = list(
            session.execute(
                select(McpToolListSnapshot)
                .where(
                    McpToolListSnapshot.server_id == server_id,
                    McpToolListSnapshot.read_date == target_date,
                )
                .order_by(McpToolListSnapshot.tool_name)
            ).scalars()
        )
        return len(rows), rows

    detailed_date = _latest_source_date(session, server_id, "mcpsec_")
    names_date = _latest_source_date(session, server_id, "a2ui_")
    picks = [(detailed_date, "mcpsec_"), (names_date, "a2ui_")]
    by_name: Dict[str, McpToolListSnapshot] = {}
    # Rows of any other source on the newest date keep answering, below both kinds.
    for row in session.execute(
        select(McpToolListSnapshot).where(
            McpToolListSnapshot.server_id == server_id,
            McpToolListSnapshot.read_date == target_date,
        )
    ).scalars():
        source = (row.source or "").lower()
        if not (source.startswith("mcpsec_") or source.startswith("a2ui_")):
            by_name[str(row.tool_name)] = row
    for day, prefix in reversed(picks):  # names-only first, detailed overwrites
        if day is None:
            continue
        for row in session.execute(
            select(McpToolListSnapshot).where(
                McpToolListSnapshot.server_id == server_id,
                McpToolListSnapshot.read_date == day,
                McpToolListSnapshot.source.like(prefix + "%"),
            )
        ).scalars():
            by_name[str(row.tool_name)] = row
    rows = sorted(by_name.values(), key=lambda r: (str(r.read_date), str(r.tool_name)))
    return len(rows), rows


def get_action_safety_facts(
    session: Session,
    server_id: str,
    read_date: Optional[str] = None,
) -> dict:
    """Return recorded retry-safety and undo facts for one MCP server."""
    validated_date = _validate_read_date(read_date)
    # Readings are stored per listing: every listing of a server answers with the same one's.
    server_id = reading_listing(session, server_id, McpToolListSnapshot, McpHandshakeReading,
                                read_date=validated_date)
    target_date = validated_date
    if target_date is None:
        target_date = _latest_snapshot_date(session, server_id)
        if target_date is None:
            target_date = _latest_handshake_date(session, server_id)

    snapshot_date = target_date or UNKNOWN
    tools: List[Dict[str, Any]] = []
    snapshot_tool_count = 0
    gone_count = 0
    truncated = False

    if target_date is not None:
        snapshot_tool_count, rows = _snapshot_rows(
            session, server_id, target_date, pinned=validated_date is not None
        )
        latest_names = _names_on(session, server_id, _latest_snapshot_date(session, server_id))
        if validated_date is None:
            gone_count = sum(str(row.tool_name) not in latest_names for row in rows)
        truncated = snapshot_tool_count > MAX_ITEMS
        if truncated:  # tools the newest read still lists are kept before ones it does not
            kept = sorted(rows, key=lambda r: str(r.tool_name) not in latest_names)[:MAX_ITEMS]
            rows = sorted(kept, key=lambda r: (str(r.read_date), str(r.tool_name)))

        for row in rows:
            annotations_value = row.annotations
            kind = _source_kind(row.source, annotations_value)
            annotations = _normalise_annotations(annotations_value)
            detailed = kind == "detailed"

            if detailed:
                idempotent, declared = _idempotent_hint(annotations)
                undo_tools, undo_declared = _undo_tools(annotations)
            else:
                idempotent = UNKNOWN
                declared = UNKNOWN
                undo_tools = []
                undo_declared = UNKNOWN

            if len(undo_tools) > MAX_ITEMS:
                undo_tools = undo_tools[:MAX_ITEMS]
                truncated = True

            if idempotent is True:
                retry_status = "DECLARED_IDEMPOTENT"
            elif idempotent is False:
                retry_status = "DECLARED_NOT_IDEMPOTENT"
            else:
                retry_status = UNKNOWN

            undo_tool = undo_tools[0] if undo_tools else UNKNOWN
            tools.append(
                {
                    "tool_name": row.tool_name,
                    "name": row.tool_name,
                    "source_kind": kind,
                    "read_date": str(row.read_date),
                    "in_latest_read": str(row.tool_name) in latest_names,
                    "retry_safe": idempotent,
                    "idempotent": idempotent,
                    "idempotent_hint": idempotent,
                    "retry_safety": idempotent,
                    "retry_safety_declared": declared,
                    "retry_safety_status": retry_status,
                    "undo_tool": undo_tool,
                    "undo_tools": undo_tools if undo_tools else [UNKNOWN],
                    "undo_declared": undo_declared,
                }
            )

    reading = None
    if target_date is not None:
        reading = session.execute(
            select(McpHandshakeReading)
            .where(
                McpHandshakeReading.server_id == server_id,
                McpHandshakeReading.read_date == target_date,
            )
            .limit(1)
        ).scalar_one_or_none()

    snapshot_known = target_date is not None and snapshot_tool_count > 0
    return {
        "server_id": server_id,
        "read_date": snapshot_date,
        "snapshot_date": snapshot_date,
        "status": "KNOWN" if snapshot_known else UNKNOWN,
        "tool_count": snapshot_tool_count - gone_count if snapshot_known else UNKNOWN,
        "not_in_latest_read_count": gone_count if snapshot_known else UNKNOWN,
        "tools": tools,
        "handshake": _handshake_facts(reading),
        "truncated": truncated,
    }


if __name__ == "__main__":
    assert _validate_read_date("2026-12-28") == "2026-12-28"
    assert _normalise_annotations('{"idempotentHint": true}') == {"idempotentHint": True}
    assert _idempotent_hint({"idempotentHint": True}) == (True, True)
    assert _idempotent_hint({}) == (UNKNOWN, False)
    assert _undo_tools({"undoTools": ["restore_state"]}) == (["restore_state"], True)
    assert _undo_tools({}) == ([], False)
    assert _sign_in_required(200, 200) is False and _sign_in_required(200, None) == UNKNOWN
    print("PASS")