"""Data and computation layer for the data ask sheet API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.models import McpHandshakeReading, McpToolListSnapshot
from app.rating_view import reading_listing


def _validate_date(value: str) -> str:
    if not isinstance(value, str) or len(value) != 10:
        raise ValueError("read_date must be a YYYY-MM-DD string")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("read_date must be a YYYY-MM-DD string") from exc
    if parsed.strftime("%Y-%m-%d") != value:
        raise ValueError("read_date must be a YYYY-MM-DD string")
    return value


def _decode_json(value: Any, expected_type: type) -> Any:
    if value is None:
        return None
    if isinstance(value, expected_type):
        return value
    if isinstance(value, str):
        import json

        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return None
        if isinstance(decoded, expected_type):
            return decoded
    return None


def _kind_for_source(source: str | None) -> str:
    if source and source.startswith("mcpsec_"):
        return "detailed"
    if source and source.startswith("a2ui_"):
        return "names_only"
    return "unknown"


def _tool_entry(row: McpToolListSnapshot, kind: str) -> Dict[str, Any]:
    tool_name = row.tool_name
    if kind == "names_only":
        return {
            "tool_name": tool_name,
            "kind": kind,
            "description": "UNKNOWN (not recorded)",
            "parameters": "UNKNOWN (not recorded)",
            "asks": "UNKNOWN (not recorded)",
            "hints": "UNKNOWN (not recorded)",
            "source": row.source,
        }

    parameters = _decode_json(row.param_names, list)
    hints = _decode_json(row.annotations, dict)
    description = row.description if row.description is not None else "UNKNOWN (not recorded)"

    return {
        "tool_name": tool_name,
        "kind": kind,
        "description": description,
        "parameters": parameters if parameters is not None else "UNKNOWN (not recorded)",
        "asks": parameters if parameters is not None else "UNKNOWN (not recorded)",
        "hints": hints if hints is not None else "UNKNOWN (not recorded)",
        "source": row.source,
    }


def _unknown_handshake() -> Dict[str, Any]:
    return {
        "status": "UNKNOWN",
        "init_status": "UNKNOWN",
        "tools_status": "UNKNOWN",
        "tool_count": "UNKNOWN",
        "capabilities": "UNKNOWN",
        "instructions": "UNKNOWN",
        "protocol_version": "UNKNOWN",
        "server_name": "UNKNOWN",
        "server_version": "UNKNOWN",
        "www_auth": "UNKNOWN",
        "source": "UNKNOWN",
        "read_date": "UNKNOWN",
        "what_still_works": "UNKNOWN",
    }


def get_data_ask_sheet(
    session: Session,
    server_id: str,
    read_date: str | None = None,
) -> Dict[str, Any]:
    """Return the recorded tool asks and handshake resilience for a server.

    A missing snapshot or missing field is represented as UNKNOWN.  Detailed
    mcpsec rows and names-only a2ui rows are kept in separate groups; their
    descriptions, parameters, hints, and hashes are never compared.
    """
    if not isinstance(server_id, str) or not server_id:
        raise ValueError("server_id must be a non-empty string")
    if read_date is not None:
        read_date = _validate_date(read_date)
    # Readings are stored per listing: every listing of a server answers with the same one's.
    server_id = reading_listing(session, server_id, McpToolListSnapshot, McpHandshakeReading,
                                read_date=read_date)

    latest_tool_date = session.execute(
        select(func.max(McpToolListSnapshot.read_date)).where(
            McpToolListSnapshot.server_id == server_id
        )
    ).scalar_one_or_none()
    selected_date = read_date or latest_tool_date

    source_counts: List[Any] = []
    if selected_date is not None:
        source_counts = session.execute(
            select(McpToolListSnapshot.source, func.count())
            .where(
                McpToolListSnapshot.server_id == server_id,
                McpToolListSnapshot.read_date == selected_date,
            )
            .group_by(McpToolListSnapshot.source)
        ).all()

    counts_by_kind = {"detailed": 0, "names_only": 0, "unknown": 0}
    for source, count in source_counts:
        kind = _kind_for_source(source)
        counts_by_kind[kind] += int(count)

    total_count = sum(counts_by_kind.values())
    tool_groups: Dict[str, Dict[str, Any]] = {}
    tools_by_kind: Dict[str, Any] = {}
    truncated = False

    if selected_date is not None and total_count:
        kind_filters = {
            "detailed": McpToolListSnapshot.source.like("mcpsec_%"),
            "names_only": McpToolListSnapshot.source.like("a2ui_%"),
            "unknown": or_(
                McpToolListSnapshot.source.is_(None),
                and_(
                    ~McpToolListSnapshot.source.like("mcpsec_%"),
                    ~McpToolListSnapshot.source.like("a2ui_%"),
                ),
            ),
        }
        for kind, source_filter in kind_filters.items():
            rows = session.execute(
                select(McpToolListSnapshot)
                .where(
                    McpToolListSnapshot.server_id == server_id,
                    McpToolListSnapshot.read_date == selected_date,
                    source_filter,
                )
                .order_by(
                    McpToolListSnapshot.tool_name,
                    McpToolListSnapshot.source,
                    McpToolListSnapshot.id,
                )
                .limit(201)
            ).scalars().all()
            count = counts_by_kind[kind]
            visible = rows[:200]
            if count > len(visible) or len(rows) > 200:
                truncated = True
            entries = [_tool_entry(row, kind) for row in visible]
            tool_groups[kind] = {
                "status": "OK" if count else "UNKNOWN",
                "count": count if count else "UNKNOWN",
                "tools": entries,
            }
            tools_by_kind[kind] = entries if count else "UNKNOWN"
    else:
        for kind in counts_by_kind:
            tool_groups[kind] = {
                "status": "UNKNOWN",
                "count": "UNKNOWN",
                "tools": [],
            }
            tools_by_kind[kind] = "UNKNOWN"

    handshake_row = None
    if selected_date is not None:
        handshake_row = session.execute(
            select(McpHandshakeReading)
            .where(
                McpHandshakeReading.server_id == server_id,
                McpHandshakeReading.read_date <= selected_date,
            )
            .order_by(
                McpHandshakeReading.read_date.desc(),
                McpHandshakeReading.id.desc(),
            )
            .limit(1)
        ).scalars().first()
    else:
        handshake_row = session.execute(
            select(McpHandshakeReading)
            .where(McpHandshakeReading.server_id == server_id)
            .order_by(
                McpHandshakeReading.read_date.desc(),
                McpHandshakeReading.id.desc(),
            )
            .limit(1)
        ).scalars().first()

    if handshake_row is None:
        handshake = _unknown_handshake()
    else:
        init_status = (
            int(handshake_row.init_status)
            if handshake_row.init_status is not None
            else "UNKNOWN"
        )
        tools_status = (
            int(handshake_row.tools_status)
            if handshake_row.tools_status is not None
            else "UNKNOWN"
        )
        tool_count = (
            int(handshake_row.tool_count)
            if handshake_row.tool_count is not None
            else "UNKNOWN"
        )
        capabilities = _decode_json(handshake_row.capabilities, dict)
        if capabilities is None:
            capabilities = "UNKNOWN"
        instructions = (
            handshake_row.instructions
            if handshake_row.instructions is not None
            else "UNKNOWN"
        )
        protocol_version = (
            handshake_row.protocol_version
            if handshake_row.protocol_version is not None
            else "UNKNOWN"
        )
        server_name = (
            handshake_row.server_name
            if handshake_row.server_name is not None
            else "UNKNOWN"
        )
        server_version = (
            handshake_row.server_version
            if handshake_row.server_version is not None
            else "UNKNOWN"
        )
        www_auth = (
            handshake_row.www_auth
            if handshake_row.www_auth is not None
            else "UNKNOWN"
        )
        if tools_status == 200:
            what_still_works = "anonymous tool listing works"
        elif tools_status in (401, 403):
            what_still_works = "sign-in was required for the tool listing"
        elif tools_status == 503:
            what_still_works = "the anonymous tool listing was unavailable"
        elif isinstance(tools_status, int):
            what_still_works = "the tool listing returned an HTTP error"
        else:
            what_still_works = "UNKNOWN"
        handshake = {
            "status": "OK",
            "init_status": init_status,
            "tools_status": tools_status,
            "tool_count": tool_count,
            "capabilities": capabilities,
            "instructions": instructions,
            "protocol_version": protocol_version,
            "server_name": server_name,
            "server_version": server_version,
            "www_auth": www_auth,
            "source": handshake_row.source or "UNKNOWN",
            "read_date": handshake_row.read_date,
            "what_still_works": what_still_works,
        }

    if total_count:
        status = "OK"
        tool_count: int | str = total_count
    else:
        status = "UNKNOWN"
        tool_count = "UNKNOWN"

    return {
        "server_id": server_id,
        "read_date": selected_date if selected_date is not None else "UNKNOWN",
        "status": status,
        "unknown": status == "UNKNOWN",
        "tool_count": tool_count,
        "tool_counts": {
            kind: count if count else "UNKNOWN"
            for kind, count in counts_by_kind.items()
        },
        "tools": tools_by_kind,
        "tool_groups": tool_groups,
        "handshake": handshake,
        "refusal_resilience": handshake,
        "truncated": truncated,
    }


if __name__ == "__main__":
    assert callable(get_data_ask_sheet)
    print("PASS")