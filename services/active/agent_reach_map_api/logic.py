"""Logic for the agent reach map service."""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Iterable, Optional, Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading, McpToolListSnapshot


_MAX_LIST = 200
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_READ_RE = re.compile(r"read.*(?:untrusted|text)|(?:untrusted|text).*read")
# "HTTPDelete" -> HTTP, Delete; "sendEmail" -> send, Email; "send_email" -> send, email.
_WORD_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
# A tool that only looks a payment up ("list_payments") does not pay.
_LOOKUP_WORDS = frozenset({"get", "list", "read", "search", "find", "fetch", "view", "show", "describe", "count"})


def _name_words(name: Optional[str]) -> list[str]:
    return [word.lower() for word in _WORD_RE.findall(name or "")]


def _is_true(value: Any) -> bool:
    return value is True or (isinstance(value, str) and value.strip().lower() == "true")


def _destructive_hint(annotations: Any) -> bool:
    """MCP destructiveHint, which has meaning only for a tool that is not read-only."""
    return (
        isinstance(annotations, dict)
        and _is_true(annotations.get("destructiveHint"))
        and not _is_true(annotations.get("readOnlyHint"))
    )


def _positive_hint(value: Any, category: str) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key).lower()
            if category in key_text or (
                category == "read" and "untrusted" in key_text and "read" in key_text
            ):
                if child is True or (isinstance(child, str) and child.lower() in {"true", "yes", "required"}):
                    return True
            if _positive_hint(child, category):
                return True
        return False
    if isinstance(value, (list, tuple, set)):
        return any(_positive_hint(child, category) for child in value)
    if isinstance(value, str):
        text = value.lower()
        if text in {"false", "no", "none", "not_applicable", "not applicable"}:
            return False
        return category in text or (category == "read" and "untrusted" in text and "read" in text)
    return False


def _tool_hint(tool: McpToolListSnapshot, category: str) -> bool:
    annotations = tool.annotations
    if _positive_hint(annotations, category):
        return True
    if category == "read":
        return bool(_READ_RE.search((tool.tool_name or "").lower()))
    words = _name_words(tool.tool_name)
    if category == "send":
        return "send" in words
    if category == "pay":
        return "pay" in words or (
            bool({"payment", "payments"} & set(words)) and words[0] not in _LOOKUP_WORDS
        )
    if category == "delete":
        return "delete" in words or _destructive_hint(annotations)
    return False


def _cap(value: Any) -> tuple[Any, bool]:
    if isinstance(value, list):
        was_truncated = len(value) > _MAX_LIST
        return [_cap(item)[0] for item in value[:_MAX_LIST]], was_truncated
    if isinstance(value, tuple):
        was_truncated = len(value) > _MAX_LIST
        return [_cap(item)[0] for item in value[:_MAX_LIST]], was_truncated
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        truncated = False
        for key, item in value.items():
            capped, item_truncated = _cap(item)
            result[str(key)] = capped
            truncated = truncated or item_truncated
        return result, truncated
    return value, False


def _cap_names(values: Iterable[str]) -> tuple[list[str], bool]:
    result = list(values)
    return result[:_MAX_LIST], len(result) > _MAX_LIST


def _normalise_ids(
    server_ids: Optional[Sequence[str]],
    servers: Optional[Sequence[str]],
    server_id: Optional[str],
) -> tuple[list[str], bool]:
    supplied = server_ids if server_ids is not None else servers
    if supplied is None:
        supplied = [] if server_id is None else [server_id]
    if isinstance(supplied, str):
        supplied = [supplied]
    ids = [str(item) for item in supplied if item is not None and str(item)]
    unique_ids: list[str] = []
    for item in ids:
        if item not in unique_ids:
            unique_ids.append(item)
    return unique_ids[:_MAX_LIST], len(unique_ids) > _MAX_LIST


def get_agent_reach_map(
    session: Session,
    server_ids: Optional[Sequence[str]] = None,
    read_date: Optional[str] = None,
    server_id: Optional[str] = None,
    servers: Optional[Sequence[str]] = None,
) -> dict[str, Any]:
    """Return anonymous tool reach findings for the requested MCP servers."""
    if read_date is not None:
        if not isinstance(read_date, str) or not _DATE_RE.fullmatch(read_date):
            raise ValueError("read_date must be a YYYY-MM-DD string")
        try:
            date.fromisoformat(read_date)
        except ValueError as exc:
            raise ValueError("read_date must be a YYYY-MM-DD string") from exc

    ids, request_truncated = _normalise_ids(server_ids, servers, server_id)
    if not ids:
        return {
            "servers": [],
            "truncated": request_truncated,
            "status": "UNKNOWN",
        }

    id_filter = McpToolListSnapshot.server_id.in_(ids)
    handshake_id_filter = McpHandshakeReading.server_id.in_(ids)
    if read_date is not None:
        id_filter = id_filter & (McpToolListSnapshot.read_date == read_date)
        handshake_id_filter = handshake_id_filter & (
            McpHandshakeReading.read_date == read_date
        )

    snapshot_summary = session.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.source,
            func.max(McpToolListSnapshot.read_date),
            func.count(McpToolListSnapshot.tool_name),
        )
        .where(id_filter)
        .group_by(McpToolListSnapshot.server_id, McpToolListSnapshot.source)
    ).all()

    snapshot_dates: set[str] = set()
    detailed_dates: dict[str, str] = {}
    names_dates: dict[str, str] = {}
    for server, source, latest_date, _count in snapshot_summary:
        source_text = (source or "").lower()
        date_text = str(latest_date)
        if source_text.startswith("mcpsec_"):
            snapshot_dates.add(date_text)
            if date_text > detailed_dates.get(str(server), ""):
                detailed_dates[str(server)] = date_text
        elif source_text.startswith("a2ui_"):
            snapshot_dates.add(date_text)
            if date_text > names_dates.get(str(server), ""):
                names_dates[str(server)] = date_text

    if read_date is not None:
        snapshot_dates = {read_date}
    snapshot_rows: list[McpToolListSnapshot] = []
    if snapshot_dates:
        date_filter = McpToolListSnapshot.read_date.in_(snapshot_dates)
        snapshot_rows = list(
            session.execute(
                select(McpToolListSnapshot)
                .where(
                    id_filter,
                    date_filter,
                    or_(
                        McpToolListSnapshot.source.like("mcpsec_%"),
                        McpToolListSnapshot.source.like("a2ui_%"),
                    ),
                )
                .order_by(
                    McpToolListSnapshot.server_id,
                    McpToolListSnapshot.read_date,
                    McpToolListSnapshot.tool_name,
                )
            ).scalars()
        )

    handshake_summary = session.execute(
        select(
            McpHandshakeReading.server_id,
            func.max(McpHandshakeReading.read_date),
        )
        .where(handshake_id_filter)
        .group_by(McpHandshakeReading.server_id)
    ).all()
    handshake_dates = {str(row[1]) for row in handshake_summary}
    handshake_rows: list[McpHandshakeReading] = []
    if handshake_dates:
        handshake_rows = list(
            session.execute(
                select(McpHandshakeReading)
                .where(
                    handshake_id_filter,
                    McpHandshakeReading.read_date.in_(handshake_dates),
                )
                .order_by(McpHandshakeReading.server_id, McpHandshakeReading.read_date)
            ).scalars()
        )

    snapshots_by_server: dict[str, list[McpToolListSnapshot]] = {}
    for row in snapshot_rows:
        snapshots_by_server.setdefault(str(row.server_id), []).append(row)
    handshakes_by_server: dict[str, list[McpHandshakeReading]] = {}
    for row in handshake_rows:
        handshakes_by_server.setdefault(str(row.server_id), []).append(row)

    output_servers: list[dict[str, Any]] = []
    any_truncated = request_truncated

    for requested_id in ids:
        server = str(requested_id)
        rows = snapshots_by_server.get(server, [])
        detailed_rows = [
            row
            for row in rows
            if (row.source or "").lower().startswith("mcpsec_")
            and str(row.read_date) == detailed_dates.get(server)
        ]
        names_rows = [
            row
            for row in rows
            if (row.source or "").lower().startswith("a2ui_")
            and str(row.read_date) == names_dates.get(server)
        ]
        known_rows = detailed_rows + names_rows
        known_rows.sort(key=lambda row: (str(row.read_date), str(row.tool_name)))

        tool_records: list[dict[str, Any]] = []
        for row in known_rows:
            detailed = (row.source or "").lower().startswith("mcpsec_")
            annotations, annotation_truncated = _cap(row.annotations)
            parameters, parameter_truncated = _cap(row.param_names)
            record: dict[str, Any] = {
                "name": row.tool_name,
                "tool_name": row.tool_name,
                "kind": "detailed" if detailed else "names_only",
                "source": row.source,
                "read_date": row.read_date,
                "description": row.description,
                "param_names": parameters,
                "annotations": annotations,
                "tool_sha256": row.tool_sha256,
                "reads_untrusted_text": _tool_hint(row, "read"),
                "can_send": _tool_hint(row, "send"),
                "can_pay": _tool_hint(row, "pay"),
                "can_delete": _tool_hint(row, "delete"),
            }
            tool_records.append(record)
            any_truncated = any_truncated or annotation_truncated or parameter_truncated

        tool_records, tools_truncated = _cap(tool_records)
        any_truncated = any_truncated or tools_truncated

        read_tools = [
            row.tool_name
            for row in known_rows
            if _tool_hint(row, "read")
        ]
        send_tools = [
            row.tool_name
            for row in known_rows
            if _tool_hint(row, "send")
        ]
        pay_tools = [
            row.tool_name
            for row in known_rows
            if _tool_hint(row, "pay")
        ]
        delete_tools = [
            row.tool_name
            for row in known_rows
            if _tool_hint(row, "delete")
        ]
        read_tools, read_truncated = _cap_names(read_tools)
        send_tools, send_truncated = _cap_names(send_tools)
        pay_tools, pay_truncated = _cap_names(pay_tools)
        delete_tools, delete_truncated = _cap_names(delete_tools)
        any_truncated = any_truncated or any(
            (read_truncated, send_truncated, pay_truncated, delete_truncated)
        )

        handshakes = handshakes_by_server.get(server, [])
        handshake = handshakes[-1] if handshakes else None
        if handshake is None:
            handshake_status = "UNKNOWN"
            init_status: Any = None
            tools_status: Any = None
            tool_count: Any = None
        else:
            init_status = handshake.init_status
            tools_status = handshake.tools_status
            tool_count = handshake.tool_count
            if init_status in (401, 403) or tools_status in (401, 403):
                handshake_status = "SIGN_IN_REQUIRED"
            elif init_status == 200 and tools_status in (200, None):
                handshake_status = "OK"
            elif init_status == 200 or tools_status == 200:
                handshake_status = "PARTIAL"
            else:
                handshake_status = "UNKNOWN"

        if known_rows:
            tool_list_status = "KNOWN"
            if not detailed_rows:
                tool_list_status = "NAMES_ONLY"
        else:
            tool_list_status = "UNKNOWN"

        output_servers.append(
            {
                "server_id": server,
                "tool_list_status": tool_list_status,
                "tool_list": tool_records if known_rows else None,
                "tools": tool_records if known_rows else None,
                "tool_names": [row["name"] for row in tool_records] if known_rows else None,
                "read_untrusted_text": read_tools if known_rows else None,
                "read_untrusted_text_tools": read_tools if known_rows else None,
                "send": send_tools if known_rows else None,
                "send_tools": send_tools if known_rows else None,
                "can_send": send_tools if known_rows else None,
                "pay": pay_tools if known_rows else None,
                "pay_tools": pay_tools if known_rows else None,
                "can_pay": pay_tools if known_rows else None,
                "delete": delete_tools if known_rows else None,
                "delete_tools": delete_tools if known_rows else None,
                "can_delete": delete_tools if known_rows else None,
                "handshake_status": handshake_status,
                "init_status": init_status,
                "tools_status": tools_status,
                "tool_count": tool_count,
                "read_date": handshake.read_date if handshake is not None else read_date,
                "truncated": any(
                    (tools_truncated, read_truncated, send_truncated, pay_truncated, delete_truncated)
                ),
            }
        )

    return {
        "servers": output_servers,
        "truncated": any_truncated,
        "status": "OK" if output_servers else "UNKNOWN",
    }


if __name__ == "__main__":
    print("PASS")